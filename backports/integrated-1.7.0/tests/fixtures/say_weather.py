#!/usr/bin/python3
"""Short ZIP-based local weather speech. No radio action without --play."""
import argparse
import concurrent.futures
import configparser
from datetime import datetime
import fcntl
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import syslog
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

from asl_allmon.speech import load_profile, FILTER

CONFIG = '/etc/allmon3/weather.ini'
ZIP_DATA = Path('/usr/share/allmon3-weather/zipcodes.json')
CACHE = Path('/var/cache/allmon3-weather')
USER_AGENT = 'Allmon3-Say-Weather/1.2 (KJ6DZB local amateur-radio weather announcement)'


def fetch(url):
    for attempt in range(2):
        try:
            request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
            with urllib.request.urlopen(request, timeout=8) as response:
                raw = response.read(262145)
            if len(raw) > 262144:
                raise ValueError('Weather response too large')
            return json.loads(raw)
        except urllib.error.HTTPError as exc:
            if exc.code not in (408, 429, 500, 502, 503, 504) or attempt:
                raise
        except (urllib.error.URLError, TimeoutError):
            if attempt:
                raise
        time.sleep(1)


def number(value, minimum, maximum):
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError('Missing numeric reading')
    if not math.isfinite(value) or not minimum <= value <= maximum:
        raise ValueError('Invalid reading')
    return int(math.floor(value + 0.5))


def current(data, age, now):
    row = data['current']
    timestamp = row['time']
    if isinstance(timestamp, bool) or not isinstance(timestamp, (int, float)):
        raise ValueError('Missing observation time')
    if not math.isfinite(timestamp) or not -900 <= now - timestamp <= age:
        raise ValueError('Weather data is stale or in the future')
    return row


def category(aqi):
    for upper, label in [(50, 'good'), (100, 'moderate'),
                         (150, 'unhealthy for sensitive groups'), (200, 'unhealthy'),
                         (300, 'very unhealthy'), (500, 'hazardous')]:
        if aqi <= upper:
            return label
    raise ValueError('AQI outside supported range')


def load_settings(path, node):
    cfg = configparser.ConfigParser(interpolation=None)
    if not cfg.read(path) or 'weather' not in cfg:
        raise ValueError('Weather configuration is missing')
    settings = dict(cfg['weather'])
    if not re.fullmatch(r'[0-9]{1,10}', node):
        raise ValueError('Invalid local node')
    if node not in settings.get('nodes', '').replace(',', ' ').split():
        raise ValueError('Weather is not enabled for this local node')
    if 'node-' + node in cfg:
        settings.update(cfg['node-' + node])
    if not re.fullmatch(r'[0-9]{5}', settings.get('zip', '')):
        raise ValueError('Set a five-digit US ZIP code in weather.ini')
    return settings


def nws_url(url):
    parsed = urllib.parse.urlsplit(url)
    if parsed.scheme != 'https' or parsed.netloc != 'api.weather.gov':
        raise ValueError('Unexpected NWS endpoint')
    return url


def locate_zip(zip_code, getter):
    if ZIP_DATA.exists():
        row = json.loads(ZIP_DATA.read_text()).get(zip_code)
        if row:
            return {'post code': zip_code, 'country abbreviation': row['country'],
                    '_source': 'GeoNames bundled U.S./territory postal coordinates',
                    'places': [{'place name': row['place'], 'latitude': row['latitude'],
                                'longitude': row['longitude'], 'state abbreviation': row.get('region', row['country'])}]}
    return getter('https://api.zippopotam.us/us/' + zip_code)


def nws_hourly(data, now):
    props = data['properties']
    stamp = datetime.fromisoformat(props['updateTime'].replace('Z', '+00:00'))
    if stamp.tzinfo is None or not -900 <= now-stamp.timestamp() <= 43200:
        raise ValueError('NWS forecast update is stale or invalid')
    for period in props['periods']:
        start = datetime.fromisoformat(period['startTime'].replace('Z', '+00:00'))
        end = datetime.fromisoformat(period['endTime'].replace('Z', '+00:00'))
        if start.tzinfo is None or end.tzinfo is None:
            continue
        if start.timestamp() <= now < end.timestamp() and end.timestamp()-start.timestamp() <= 7200:
            value = period['temperature']
            number(value, -100, 150)
            if period['temperatureUnit'] == 'C': value = value * 9 / 5 + 32
            elif period['temperatureUnit'] != 'F': raise ValueError('Unknown forecast temperature unit')
            number(value, -150, 150)
            humidity = period['relativeHumidity']
            if humidity['unitCode'] != 'wmoUnit:percent': raise ValueError('Unknown forecast humidity unit')
            number(humidity['value'], 0, 100)
            return {'time': start.timestamp(), 'temperature_2m': value,
                    'relative_humidity_2m': humidity['value'], 'estimated': True,
                    'forecast_updated': stamp.timestamp()}
    raise ValueError('No NWS forecast period covering the current time')


def nws_observation(data, now):
    props = data['properties']
    stamp = datetime.fromisoformat(props['timestamp'].replace('Z', '+00:00'))
    if stamp.tzinfo is None:
        raise ValueError('NWS observation lacks timezone')
    temperature, humidity = props['temperature'], props['relativeHumidity']
    value = temperature['value']
    number(value, -100, 150)  # Reject missing, boolean and non-finite values.
    if temperature['unitCode'] == 'wmoUnit:degC':
        value = value * 9 / 5 + 32
    elif temperature['unitCode'] != 'wmoUnit:degF':
        raise ValueError('Unexpected NWS temperature unit')
    number(value, -150, 150)
    if humidity['unitCode'] != 'wmoUnit:percent':
        raise ValueError('Unexpected NWS humidity unit')
    number(humidity['value'], 0, 100)
    row = {'time': stamp.timestamp(), 'temperature_2m': value,
           'relative_humidity_2m': humidity['value']}
    return current({'current': row}, 5400, now)


def aviation_observation(data, now):
    temperature, dewpoint = data['temp'], data['dewp']
    number(temperature, -100, 65)
    number(dewpoint, -100, 65)
    if dewpoint > temperature + 1:
        raise ValueError('METAR dewpoint exceeds temperature')
    humidity = min(100, 100 * math.exp(17.625*dewpoint/(243.04+dewpoint) - 17.625*temperature/(243.04+temperature)))
    return current({'current': {'time': data['obsTime'],
                    'temperature_2m': temperature*9/5+32,
                    'relative_humidity_2m': humidity}}, 5400, now)


def nws_stations(latitude, longitude, stations_url, getter, now):
    stations = getter(nws_url(stations_url))['features']
    candidates = []
    for station in stations:
        try:
            ident = station['properties']['stationIdentifier']
            lon, lat = station['geometry']['coordinates'][:2]
            if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
                continue
            if not re.fullmatch(r'[A-Z0-9]{3,10}', ident):
                continue
            # Geographic distance, in km; avoid distant reports for a local ZIP.
            a = math.sin(math.radians(lat-latitude)/2)**2 + math.cos(math.radians(latitude))*math.cos(math.radians(lat))*math.sin(math.radians(lon-longitude)/2)**2
            distance = 6371 * 2 * math.asin(math.sqrt(min(1, max(0, a))))
            if math.isfinite(distance) and distance <= 80:
                candidates.append((distance, ident, station['properties'].get('name', ident)))
        except (KeyError, TypeError, ValueError):
            continue
    candidates.sort()
    selected = candidates[:3]
    # Include a nearby airport/METAR station: some mesonet stations have no
    # observations in the public API even when present in its station index.
    airport = next((x for x in candidates if re.fullmatch(r'[A-Z]{4}', x[1])), None)
    if airport and airport not in selected:
        selected.append(airport)
    if not selected:
        raise ValueError('No nearby NWS stations')
    observations, failures = [], []
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        futures = {station: pool.submit(getter, f'https://api.weather.gov/stations/{station[1]}/observations/latest') for station in selected}
        for station, future in futures.items():
            try:
                observations.append((station, nws_observation(future.result(), now)))
            except Exception as exc:
                failures.append(f'{station[1]}: {exc}')
    best_distance = min((x[0][0] for x in observations), default=math.inf)
    if not observations or (airport and airport[0] < best_distance):
        airports = {x[1]: x for x in candidates if re.fullmatch(r'[A-Z]{4}', x[1]) and x[0] < best_distance}
        airports = dict(list(airports.items())[:3])
        if airports:
            try:
                query = urllib.parse.urlencode({'ids': ','.join(airports), 'format': 'json'})
                metars = getter('https://aviationweather.gov/api/data/metar?' + query)
                aviation = []
                for item in metars:
                    if not isinstance(item, dict) or item.get('icaoId') not in airports:
                        continue
                    try:
                        aviation.append((airports[item['icaoId']], aviation_observation(item, now)))
                    except (KeyError, TypeError, ValueError):
                        continue
                if aviation:
                    station, row = min(aviation, key=lambda item: item[0][0])
                    return row, f'NOAA Aviation Weather / {station[1]} ({station[0]:.1f} km from ZIP center; humidity derived from observed temperature/dewpoint)'
            except Exception as exc:
                failures.append('NOAA Aviation Weather: ' + str(exc))
        if not observations:
            raise ValueError('No fresh complete NWS/NOAA observations: ' + '; '.join(failures))
    station, row = min(observations, key=lambda item: item[0][0])
    return row, f'National Weather Service / {station[1]} ({station[2]}, {station[0]:.1f} km from ZIP center)'


def nws_weather(latitude, longitude, getter, now, region=None):
    point = getter(f'https://api.weather.gov/points/{latitude:.4f},{longitude:.4f}')['properties']
    stations_url = point.get('observationStations')
    if not stations_url and region and re.fullmatch(r'[A-Z]{2}', region):
        stations_url = 'https://api.weather.gov/stations?state=' + region
    try:
        if not stations_url: raise ValueError('No NWS station index for this location')
        return nws_stations(latitude, longitude, stations_url, getter, now)
    except Exception as exc:
        observation_error = str(exc)
    try:
        url = nws_url(point['forecastHourly'])
        row = nws_hourly(getter(url), now)
        row['observation_error'] = observation_error
        return row, 'National Weather Service hourly forecast (estimated current conditions)'
    except Exception as exc:
        raise ValueError(f'{observation_error}; hourly forecast: {exc}') from exc


def weather_reading(latitude, longitude, fallback_url, getter, now, region=None):
    try:
        row, source = nws_weather(latitude, longitude, getter, now, region)
        return row, source, None
    except Exception as exc:
        primary_error = str(exc)
    try:
        row = current(getter(fallback_url), 5400, now)
        if not any(isinstance(row.get(k), (int, float)) and not isinstance(row.get(k), bool)
                   for k in ('temperature_2m', 'relative_humidity_2m')):
            raise ValueError('Fallback has no weather readings')
        row['estimated'] = True
        return row, 'Open-Meteo (fallback)', primary_error
    except Exception as exc:
        raise ValueError(f'NWS: {primary_error}; Open-Meteo fallback: {exc}') from exc


def report(zip_code, getter=fetch, now=None):
    if not re.fullmatch(r'[0-9]{5}', zip_code):
        raise ValueError('Invalid ZIP code')
    now = time.time() if now is None else now
    location = locate_zip(zip_code, getter)
    if str(location.get('post code')) != zip_code or location.get('country abbreviation') not in {'US','PR','VI','GU','AS','MP'}:
        raise ValueError('ZIP lookup returned a different location')
    place = location['places'][0]
    latitude, longitude = float(place['latitude']), float(place['longitude'])
    if not math.isfinite(latitude) or not math.isfinite(longitude) or not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        raise ValueError('Invalid ZIP coordinates')
    city = re.sub(r"[^A-Za-z0-9 .'-]", '', place['place name'])[:60].strip()
    if not city:
        city = 'ZIP ' + ' '.join(zip_code)
    query = urllib.parse.urlencode({'latitude': latitude, 'longitude': longitude,
                                   'timeformat': 'unixtime'})
    urls = {
        'weather': 'https://api.open-meteo.com/v1/forecast?' + query +
                   '&current=temperature_2m,relative_humidity_2m&temperature_unit=fahrenheit',
        'air': 'https://air-quality-api.open-meteo.com/v1/air-quality?' + query + '&current=us_aqi',
    }
    readings, errors = {}, {}
    weather_source = 'Unavailable (NWS and Open-Meteo fallback)'
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        futures = {'weather': pool.submit(weather_reading, latitude, longitude, urls['weather'], getter, now, place.get('state abbreviation')),
                   'air': pool.submit(getter, urls['air'])}
        for name, future in futures.items():
            try:
                if name == 'weather':
                    readings[name], weather_source, primary_error = future.result()
                    if primary_error:
                        errors['nws_primary'] = primary_error
                    if readings[name].get('observation_error'):
                        errors['nws_observations'] = readings[name]['observation_error']
                else:
                    readings[name] = current(future.result(), 10800, now)
            except Exception as exc:
                errors[name] = str(exc)
    text = ['QST - ' + city + ' weather.']
    values = {}
    for field, label, limits, unit in [
        ('temperature_2m', 'Temperature', (-150, 150), 'degrees Fahrenheit'),
        ('relative_humidity_2m', 'Humidity', (0, 100), 'percent'),
    ]:
        try:
            value = number(readings.get('weather', {}).get(field), *limits)
            values[field] = value
            spoken_label = 'Temperature report' if field == 'temperature_2m' else label
            if readings.get('weather', {}).get('estimated'):
                spoken_label = 'Estimated ' + spoken_label.lower()
            separator = ' -' if field == 'temperature_2m' else ' '
            text.append(f'{spoken_label}{separator}{value} {unit}.')
        except ValueError:
            text.append(f'{label} unavailable.')
    try:
        aqi = number(readings.get('air', {}).get('us_aqi'), 0, 500)
        values['us_aqi'] = aqi
        text.append(f'Air quality index {aqi}.')
    except ValueError:
        text.append('Air quality unavailable.')
    if not values:
        raise ValueError('Fresh weather and air quality are unavailable; no announcement queued')
    return {'zip': zip_code, 'place': city, 'text': ' '.join(text), 'values': values,
            'times': {key: val['time'] for key, val in readings.items()}, 'errors': errors,
            'weather_kind': 'estimate' if readings.get('weather', {}).get('estimated') else ('observation' if 'weather' in readings else 'unavailable'),
            'sources': {'location': location.get('_source', 'Zippopotam.us'), 'weather': weather_source,
                        'air_quality': 'Open-Meteo / CAMS model (estimated US AQI)'}}


def speech_text(text):
    speech = 'Q S T. ' + text[6:] if text.startswith('QST - ') else text
    # The template dash means a pause. Preserve an actual negative temperature.
    return re.sub(r'(temperature report) -', r'\1, ', speech, flags=re.IGNORECASE)


def render(text, destination, settings):
    profile = load_profile(legacy=settings)
    destination = Path(destination)
    with tempfile.TemporaryDirectory(dir=destination.parent) as temp:
        wav = Path(temp) / 'weather.wav'
        raw = Path(temp) / 'weather.ulaw'
        profile.check_model()
        subprocess.run(profile.command(wav),
                       input=speech_text(text), text=True, capture_output=True, check=True, timeout=90)
        subprocess.run(['ffmpeg', '-nostdin', '-hide_banner', '-loglevel', 'error', '-y',
                        '-i', str(wav), '-af', FILTER,
                        '-ar', '8000', '-ac', '1', '-c:a', 'pcm_mulaw', '-f', 'mulaw', str(raw)],
                       capture_output=True, check=True, timeout=30)
        if not 800 <= raw.stat().st_size <= 45 * 8000:
            raise ValueError('Weather speech must be between 0.1 and 45 seconds')
        os.chmod(raw, 0o644)
        os.replace(raw, destination)
    return destination.stat().st_size / 8000


def play(node, path):
    if not re.fullmatch(r'[0-9]{1,10}', node):
        raise ValueError('Invalid node')
    if path.parent != CACHE or not re.fullmatch(r'weather-[0-9]+-[0-9]+\.ulaw', path.name):
        raise ValueError('Invalid playback path')
    result = subprocess.run(['/usr/sbin/asterisk', '-rx', f'rpt localplay {node} {path.with_suffix("")}'],
                            capture_output=True, text=True, check=True, timeout=10)
    if any(word in (result.stdout + result.stderr).lower() for word in
           ('no such command', 'unable to connect', 'unknown node', 'not ready', 'usage:')):
        raise ValueError('Asterisk rejected weather playback')


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--node', required=True)
    parser.add_argument('--config', default=CONFIG)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--text', action='store_true', help='fetch/report only (default)')
    mode.add_argument('--render', metavar='PATH', help='render speech without radio playback')
    mode.add_argument('--play', action='store_true', help='announce on the local radio only')
    args = parser.parse_args(argv)
    try:
        settings = load_settings(args.config, args.node)
        if not args.play:
            data = report(settings['zip'])
            if args.render:
                data['seconds'] = render(data['text'], Path(args.render), settings)
            print(json.dumps(data))
            return 0
        # One in-flight request per node and at most one announcement per minute.
        with (CACHE / ('node-' + args.node + '.lock')).open('a') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise ValueError('Weather request already in progress')
            stamp = CACHE / ('node-' + args.node + '.last-play')
            if stamp.exists() and time.time() - stamp.stat().st_mtime < 60:
                raise ValueError('Please wait one minute between weather announcements')
            for old in CACHE.glob('weather-' + args.node + '-*.ulaw'):
                if old.stat().st_mtime < time.time() - 600:
                    old.unlink()
            data = report(settings['zip'])
            output = CACHE / f'weather-{args.node}-{time.time_ns()}.ulaw'
            data['seconds'] = render(data['text'], output, settings)
            play(args.node, output)
            stamp.touch()
            syslog.syslog(syslog.LOG_INFO, 'Say Weather queued locally: ' + data['text'])
            print(json.dumps(data))
        return 0
    except Exception as exc:
        syslog.syslog(syslog.LOG_ERR, 'Say Weather failed: ' + str(exc))
        print('Say Weather: ' + str(exc), file=sys.stderr)
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
