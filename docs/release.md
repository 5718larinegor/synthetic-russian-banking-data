# Полный набор данных

В выпуске SRB 0.2.0-beta.3 используется профиль `mixed/full` с seed 42. Каждая пара ZIP содержит одни и те же 23 таблицы за 2024–2025 годы. Скачайте архив исходников и выберите **одну** пару.

| Формат | Первая часть | Вторая часть |
|---|---|---|
| CSV | `SRB-0.2.0-beta.3-full-csv-1of2.zip` | `SRB-0.2.0-beta.3-full-csv-2of2.zip` |
| Parquet | `SRB-0.2.0-beta.3-full-parquet-1of2.zip` | `SRB-0.2.0-beta.3-full-parquet-2of2.zip` |

CSV подходит для прямой потоковой загрузки в PostgreSQL. Parquet занимает меньше места после распаковки и сохраняет типы данных для аналитики. В первой части лежат клиенты, счета, платежи, история статусов, сессии, справочники и `manifest.json`. Во второй лежат документы, проводки, связи, остатки и выписки. Каждая таблица целиком помещается в одну из частей. Для каждого формата распакуйте оба обычных ZIP в общий пустой каталог. Склеивать файлы не нужно. Сверьте SHA-256 скачанных файлов с опубликованным списком.

## Быстрый старт с готовыми данными

Пример PowerShell 7 для PostgreSQL 16, Python 3.10, порта 5433 и каталога `C:\SRB\data`. В PATH должны быть createdb и psql. Откройте терминал в распакованном каталоге исходников. Убедитесь, что имя БД свободно. Оставьте на томе PostgreSQL место для таблиц, индексов, WAL, временных файлов и ещё 15 ГиБ резерва. Серверный диск проверяется локально по переменной SRB_DISK_PATH.

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
$env:PGHOST='127.0.0.1'
$env:PGPORT='5433'
$env:PGUSER='postgres'
$env:PGCLIENTENCODING='UTF8'
$env:SRB_DB='srb_beta_public'
createdb -T template0 -E UTF8 $env:SRB_DB
if ($LASTEXITCODE) {throw 'Use a new empty database'}
python -m exports.restore C:\SRB\data --format csv
if ($LASTEXITCODE) {throw 'Import failed'}
psql -X -d $env:SRB_DB -c 'SELECT count(*) FROM srb_public.payments'
```

Для Parquet укажите `--format parquet`. В Linux и macOS после [установки зависимостей](../README.md) выполните следующие команды.

```bash
export PGHOST=127.0.0.1 PGPORT=5433 PGUSER=postgres SRB_DB=srb_beta_public
createdb -T template0 -E UTF8 "$SRB_DB" &&
python -m exports.restore /path/to/data --format parquet &&
psql -X -d "$SRB_DB" -c 'SELECT count(*) FROM srb_public.payments'
```

Результат запроса должен быть равен **11 200 000**. Обе команды импорта используют одну транзакцию. Загрузчик сверяет SHA-256 каждого файла с манифестом и количество записей. Таблицы создаются по [типизированной схеме](../sql/import_public.sql), после загрузки добавляются [ключи и индексы](../sql/import_keys.sql). Восстанавливаются 23 первичных ключа, 40 внешних ключей и 5 ограничений уникальности. Загрузчик не заменяет существующую схему `srb_public`. При ошибке транзакция откатывается. Если база осталась пустой, повторите команду импорта без createdb.

В этой БД все таблицы находятся в `srb_public`. В запросах к исходной модели замените имена схем `srb`, `srb_meta` и `srb_export` на `srb_public`, выбирайте только [доступные поля](../schema/public_columns.json). Генератор, служебные проверки и формирование произвольных выписок используют отдельную [БД генерации](usage.md). Для анализа готовой выгрузки они не нужны.

## Контрольные суммы

До распаковки проверьте скачанные ZIP по файлу `SHA256SUMS.txt` из того же выпуска. Пример для PowerShell в каталоге со списком и архивами.

```powershell
$lines = Get-Content .\SHA256SUMS.txt
foreach ($zip in Get-ChildItem -File 'SRB-0.2.0-beta.3-*.zip') {
    $wanted = (Get-FileHash -Algorithm SHA256 $zip.FullName).Hash.ToLowerInvariant() + '  ' + $zip.Name
    if ($lines -cnotcontains $wanted) { throw "Checksum mismatch $($zip.Name)" }
    Write-Output "OK $($zip.Name)"
}
```

После импорта в PostgreSQL можно проверить весь набор ещё раз из каталога исходников. Сохраните параметры подключения к базе, где выполнялся импорт. Команда читает все 23 таблицы в порядке ключей и занимает несколько минут.

```bash
python -m exports.public_checksum --expected 1e847c59599f4de9996576ef8d6bb8fcaa6468628f384509deead16b035c0659
```

Ожидаемое значение относится к этому выпуску Full. На БД генерации та же команда читает представления `srb_public` и даёт ту же сумму. Приватная контрольная сумма `validation.checksum` учитывает дополнительные поля.

## Что сохранено в публичной проекции

Количество строк и ключевые связи сохранены. Из выгрузки исключены исходные номера счетов, карт, телефонов, банковские и налоговые реквизиты, имена клиентов, текст назначения платежа и другие поля за пределами разрешённого списка. Хеши ограниченных пространств значений могут быть сопоставимы с исходными реквизитами. Публичный набор не предназначен для реальных операций. Справочники создаются кодом проекта, внешние наборы данных не поставляются. Данные распространяются по [CC BY 4.0](../DATA-LICENSE.md), код по [MIT](../LICENSE).

Манифест общий для двух форматов. Он содержит число строк, ключи, поля, типы Arrow, версию PyArrow, параметры генерации и SHA-256 файлов. Поле checksum_output относится к служебной БД генерации. В публичной копии проверяются файлы, строки и связи. Все даты и время интерпретируются по модельному часовому поясу Europe/Moscow. В CSV пустое поле без кавычек означает NULL, пустая строка с кавычками остаётся строкой. Параметры jsonb передаются как канонический JSON. Дробные суммы имеют два разряда, курс восемь. Техническое время запуска исключено из публичного generation_runs.

## Повторная сборка из БД генерации

Задайте [переменные подключения](usage.md) к готовой БД генерации full. Для проверки используйте новый каталог. Последовательность команд для Bash выполняется с остановкой при ошибке.

```bash
set -e
python -m validation.check
python -m validation.independent_checks
python -m validation.checksum
python -m exports.export --profile full --format both --out exports/out/release
python -m exports.verify exports/out/release
for fmt in csv parquet; do
  python -m exports.pack exports/out/release --out dist --release 0.2.0-beta.3 --format "$fmt"
done
```

Проверка сопоставляет структуру и все значения в порядке ключей между CSV и Parquet. Упаковщик повторно читает содержимое каждого ZIP, сверяет хеши и размер архива. В архивы данных попадают только таблицы из разрешённого списка, инструкция, лицензия и манифест. Не прикладывайте к выпуску файлы подключения, каталог PostgreSQL, служебные дампы или историю локальной разработки.

## Локальная резервная копия и проверка восстановления

Для приватного дампа используйте средства PostgreSQL 16. Следующий пример для Bash требует нового имени базы и незанятого пути к файлу.

```bash
test ! -e private-full.dump &&
pg_dump -Fc -d "$SRB_DB" -f private-full.dump &&
createdb -T template0 -E UTF8 srb_beta_restore_local &&
pg_restore -e --no-owner -d srb_beta_restore_local private-full.dump &&
SRB_DB=srb_beta_restore_local python -m validation.checksum
```

Сопоставьте контрольную сумму с исходной БД. CSV и Parquet представляют ограниченный набор полей, поэтому полную служебную схему из них не восстанавливают.
