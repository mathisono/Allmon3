"""Shared Piper profile selection. Does not dispatch audio or change Asterisk."""
import configparser
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re

CONFIG = '/etc/allmon3/speech.ini'
DEFAULT_BIN = '/opt/allmon3-piper-1.8.0/bin/piper'
DEFAULT_DIR = '/opt/allmon3-piper-1.8.0/voices'
DEFAULT_VOICE = 'en_US-ryan-medium'
FILTER = 'aresample=8000,volume=4/3,alimiter=limit=0.95:level=false:latency=true'


def digest(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


@dataclass(frozen=True)
class SpeechProfile:
    binary: str
    model: str
    model_sha256: str
    json_sha256: str
    length_scale: str = '1.25'
    volume: str = '0.8'
    sentence_silence: str = '0.18'

    @property
    def identity(self):
        values = {**self.__dict__, 'filter': FILTER, 'format': '8000-mono-mulaw', 'revision': 4}
        return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()

    def check_model(self):
        # A running service must not render a replaced model under its old cache key.
        if digest(self.model) != self.model_sha256 or digest(self.model + '.json') != self.json_sha256:
            raise ValueError('Speech model changed: restart Allmon3 at audio idle to load the new profile')

    def command(self, output):
        return ['nice', '-n', '10', self.binary, '--model', self.model,
                '--length-scale', self.length_scale, '--volume', self.volume,
                '--sentence-silence', self.sentence_silence, '--output-file', str(output)]


def load_profile(path=CONFIG, legacy=None, environ=None):
    """Shared config wins; environment then legacy weather are absent-file fallbacks.

    An existing but malformed/unreadable config is an error, never a silent fallback.
    """
    legacy = legacy or {}
    environ = os.environ if environ is None else environ
    path = Path(path)
    if path.exists():
        config = configparser.ConfigParser(interpolation=None)
        with path.open() as stream:
            config.read_file(stream)
        if set(config.sections()) != {'speech'} or config.defaults():
            raise ValueError('speech.ini must contain only a [speech] section')
        settings = config['speech']
        if set(settings) - {'voice', 'model_dir', 'piper_bin'}:
            raise ValueError('Unknown speech.ini setting')
        voice = settings.get('voice', '')
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,99}', voice):
            raise ValueError('Set speech.voice to an installed voice name (without path or .onnx)')
        directory = Path(settings.get('model_dir', DEFAULT_DIR))
        if not directory.is_absolute():
            raise ValueError('Speech model_dir must be absolute')
        binary = settings.get('piper_bin', DEFAULT_BIN)
        model = str(directory / (voice + '.onnx'))
    else:
        binary = environ.get('ALLMON3_PIPER_BIN') or legacy.get('piper_bin') or DEFAULT_BIN
        model = environ.get('ALLMON3_PIPER_MODEL') or legacy.get('piper_model') or str(Path(DEFAULT_DIR)/(DEFAULT_VOICE+'.onnx'))
    if not Path(binary).is_absolute() or not Path(binary).is_file() or not os.access(binary, os.X_OK):
        raise ValueError('Piper executable is missing or not executable')
    if not Path(model).is_absolute() or not Path(model).is_file() or not model.endswith('.onnx'):
        raise ValueError('Piper voice model is missing or invalid')
    companion = Path(model + '.json')
    with companion.open() as stream:
        metadata = json.load(stream)
    if not isinstance(metadata, dict) or not metadata:
        raise ValueError('Piper voice configuration must be a non-empty JSON object')
    return SpeechProfile(binary, model, digest(model), digest(companion))
