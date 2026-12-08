# Scheduler time precision (audio18 backport)

## Scheduling and master enable

- **Time controls:** Once, Daily, and Weekly accept hours, minutes, and seconds
  (`HH:MM:SS`) for both audio and command schedules. Existing `HH:MM` schedules
  continue at second `00`. The scheduler checks for due work every second; this
  is not a real-time guarantee and queued work can delay a start.
- **Once:** the server timezone shown beside the date/time field. API callers may
  also supply an explicit UTC offset. Nonexistent DST wall times are rejected.
- **Daily/weekly:** the same advertised server timezone. This integrated deployment uses America/Los_Angeles.
  Missing spring-forward times are skipped; fall-back times run once. Stored next-run timestamps remain absolute instants.

