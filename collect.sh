#!/bin/bash
# Cron de collecte — Prix Carburants France
# Usage : 30 * * * * /home/ubuntu/carburants-france/collect.sh >> /var/log/carburants-collect.log 2>&1
cd /home/ubuntu/carburants-france
python3 collect/collector.py >> /var/log/carburants-collect.log 2>&1
