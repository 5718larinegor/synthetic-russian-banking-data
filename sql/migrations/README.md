# Установка схемы

Для новой выделенной базы выполните `psql -X -v ON_ERROR_STOP=1 -d "$SRB_DB" -f sql/migrations/0001_initial_schema.sql -f sql/public_projection.sql` в Bash. В PowerShell используйте `$env:SRB_DB`. Миграция 0001 подключает sql/schema.sql. Повторное применение к существующей схеме останавливается с ошибкой. Создавать новую версию следует в другой БД.
