напоминания:
1. поменять интервал на 5 минут вместо 25 секунд


## 1. Порт 5432 для связи с бд из докера занят. То же самое и с портом для app
**Решение**
Это проблема моей окружающей среды, так как у меня уже запущено бд 
под 5432 портом, то мне нужно указать свободный порт, например, 5433.
Важно, что сервисы внутри docker-compose обращаються к друг другу по
их названиям внутри докер сети и внутренним портам.

```
DATABASE_URL=postgresql+asyncpg://postgres:postgres@db:5432/postgres
```

Здесь мы обращаемся к сервису db и внутреннему порту 5432 общей сети
докер компоуза.

**Проблема**
Error response from daemon: failed to set up container networking: driver failed programming external connectivity on endpoint selectel-api-app-1 (b68a09b69ea1a143c5029586293a6d5963d5ba4015cebeb442b2b2a82ae1a1ea): Bind for 0.0.0.0:8000 failed: port is already allocated

**Решение**
Для основного сервиса app сделаем то же самое, так 
как порт 8000 занят, поэтому укажем 8001


## 2. Ошибка валидации database_url
После очередного 'docker compose down' и 'docker compose up --build' проблемы с портами
оказались решены, но дальше в консоли можно увидеть следующие логи:

app-1  |   File "/app/app/core/config.py", line 20, in <module>
app-1  |     settings = Settings()
app-1  |                ^^^^^^^^^^
...
app-1  | pydantic_core._pydantic_core.ValidationError: 1 validation error for Settings
app-1  | database_url

**Проблема**
Откроем файл ./app/core/confing.py на строке 20. Ошибка ловиться при инициализации класса.

```
class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
    )

    database_url: str = Field(
        "postgresql+asyncpg://postgres:postgres@db:5432/postgres_typo",
        validation_alias="DATABSE_URL",
    )
    log_level: str = "INFO"
    parse_schedule_minutes: int = 5


settings = Settings() # здесь выбрасывается ошибка валидации при создании объекта Settings
```

**Решение**
Ошибка ловиться при инициализации класса.
Смотрим на класс Settings и аттрибут database_url в нём. Видим опечатки.
Исправляем их. Имеем:

```
database_url: str = Field(
    "postgresql+asyncpg://postgres:postgres@db:5432/postgres",
    validation_alias="DATABASE_URL",
)
```

## 3. Ошибка фонового парсинга
Теперь приложение запускается, реагирует на событие 'startup' и вызывает
функцию _run_parse_job(). Проблема кроется в парсере, что можно заметить
по логам ниже


```
app-1  | 2026-03-17 07:08:25,559 | INFO | app.services.parser | Старт парсинга вакансий
app-1  | 2026-03-17 07:08:25,775 | INFO | httpx | HTTP Request: GET https://api.selectel.ru/proxy/public/employee/api/public/vacancies?per_page=1000&page=1 "HTTP/1.1 200 OK"
app-1  | 2026-03-17 07:08:25,778 | ERROR | app.main | Ошибка фонового парсинга: 'NoneType' object has no attribute 'name'
app-1  | Traceback (most recent call last):
app-1  |   File "/app/app/main.py", line 24, in _run_parse_job
app-1  |     await parse_and_store(session)
app-1  |   File "/app/app/services/parser.py", line 43, in parse_and_store
app-1  |     "city_name": item.city.name.strip(),
app-1  |                  ^^^^^^^^^^^^^^
```

**Проблема**
При попытке спарсить получившийся payload после сетевого запроса и валидации данных
программа пытается обратиться к несуществующему аттрибуту у 'NoneType'
> Ошибка фонового парсинга: 'NoneType' object has no attribute 'name'

**Решение**
Проверить корректность валидации полученного ответа, а также посмотреть верно ли
используются поля/аттрибуты объектов в самой функции

```
class ExternalVacancyItem(BaseModel):
    id: int
    title: str
    timetable_mode: ExternalTimetableMode
    tag: ExternalTag
    city: Optional[ExternalCity]
    published_at: datetime
    is_remote_available: bool
    is_hot: bool
```

Взглянув на схему ExternalVacanciesResponse и на cхему ExternalVacancyItem,
видно, что поле 'city' может быть None.  Однако это не учитывается в
функции parse_and_store в файле parser.py

Добавим проверку на None для item.city в следующем блоке кода:

```py
payload = await fetch_page(client, page)
parsed_payloads = []
for item in payload.items:
    parsed_payloads.append(
        {
            # ...
            "city_name": item.city.name.strip() if item.city else '',
            # ...
        }
    )
```

**Итог**
Парсер не выбрасывает ошибок, а значит мы верно добавили проверку

app-1  | 2026-03-17 07:54:42,847 | INFO | httpx | HTTP Request: GET https://api.selectel.ru/proxy/public/employee/api/public/vacancies?per_page=1000&page=1 "HTTP/1.1 200 OK"
app-1  | 2026-03-17 07:54:42,939 | INFO | app.services.parser | Парсинг завершен, новых вакансий: 25
app-1  | 2026-03-17 07:54:42,943 | INFO | apscheduler.scheduler | Adding job tentatively -- it will be properly scheduled when the scheduler starts
app-1  | 2026-03-17 07:54:42,943 | INFO | apscheduler.scheduler | Added job "_run_parse_job" to job store "default"

## 4. Конфигурация планировщика

**Проблема**
Асинхронная выполнение задачи _run_parse_job происходит в интервале 5 секунд, хотя
по требованиям должно быть 5 минут.

**Решение**
Изучить реализацию функции create_scheduler, в которую передаётся ссылка на функцию и
где добавляется задача с этой функцией

В параметрах просятся секунды, а у нас в конфиге используются минуты. 
```
scheduler.add_job(
    job,
    trigger="interval",
    seconds=settings.parse_schedule_minutes,
    coalesce=True,
    max_instances=1,
)
```

Соответственно,нужно умножать минуты на 60. Для более удобной отладки, умножим пока на 5




