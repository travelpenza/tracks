# TravelPenza — данные клуба

Открытые данные для приложения TravelPenza.

- GPX-треки лежат по папкам вида туризма: `Вело`, `Лыжи`, `Пешие`, `Сплав`, `Триатлон`.
- `tracks.geojson` — все треки одним файлом (FeatureCollection, у каждого трека упрощённая линия LineString и свойства `name`, `kind` (`bike`, `ski`, `hiking`, `water`, `triathlon`), `distance_km`, `start_date`, `days`, `moving_hours`, `ele_min_m`, `ele_max_m`, `circular`, `start_place`, `finish_place`, `source_file`). Собирается скриптом.

## Как добавить трек

1. Положить GPX в папку нужного вида туризма.
2. Запустить `python3 scripts/build_tracks.py` и проверить вывод.
3. `git add -A && git commit -m "Новые треки" && git push`.
- `club.json` — настройки клуба, описания походов и анонсы.

## club.json

- `club`: `name`, `city`, `founded_year`, `founded_date` (ГГГГ-ММ-ДД, день рождения клуба), `chat_url`, `vk_group_url`.
- `trips`: описания походов. `track` — имя GPX-файла трека; дальше по желанию `title`, `date` (ГГГГ-ММ-ДД), `kind` (`hiking`, `water`, `bike`, `ski`, `other`), `difficulty`, `description`, `distance_km`, `cover` и `photos` (пути к фото в этом репозитории), `vk_album_url`.
- `announcements`: анонсы. `title`, `start_date`, `end_date`, `kind`, `distance_km`, `cover`, `signup_url`.
