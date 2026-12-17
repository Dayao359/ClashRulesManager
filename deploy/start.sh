#!/bin/sh
set -eu
umask 077
python manage.py migrate --noinput
exec waitress-serve --host=0.0.0.0 --port=8765 --threads=8 \
    --url-scheme=https --max-request-body-size=1048576 --ident=crm config.wsgi:application
