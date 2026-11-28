import os
import time

# SQLite keeps datetimes naive: the keyset tests read them back as UTC, whatever the timezone of the machine.
os.environ['TZ'] = 'UTC'
if hasattr(time, 'tzset'):
    time.tzset()
