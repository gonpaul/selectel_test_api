Был ли использован ИИ? - Да

Как?
1. Как способ изучения структуры проекта
2. Помощь в изучении и выборе функций из документаций используемых библиотек
3. Дополнительный анализ кода на наличие возможных багов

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

```
app-1  |   File "/app/app/core/config.py", line 20, in <module>
app-1  |     settings = Settings()
app-1  |                ^^^^^^^^^^
...
app-1  | pydantic_core._pydantic_core.ValidationError: 1 validation error for Settings
app-1  | database_url
```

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

```
app-1  | 2026-03-17 07:54:42,847 | INFO | httpx | HTTP Request: GET https://api.selectel.ru/proxy/public/employee/api/public/vacancies?per_page=1000&page=1 "HTTP/1.1 200 OK"
app-1  | 2026-03-17 07:54:42,939 | INFO | app.services.parser | Парсинг завершен, новых вакансий: 25
app-1  | 2026-03-17 07:54:42,943 | INFO | apscheduler.scheduler | Adding job tentatively -- it will be properly scheduled when the scheduler starts
app-1  | 2026-03-17 07:54:42,943 | INFO | apscheduler.scheduler | Added job "_run_parse_job" to job store "default"
```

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


## 5. Ошибки в обработчике POST метода вакансии

**Проблема 1**
response_model несоответствие в обработчике POST метода вакансии.
Если вакансия уже существует, то обработчик вернёт json объект, что
нарушает правило `response_model=VacancyRead`

**Проблема 2**
В этой же ситуации возвращается статус HTTP 200. Этот код подразумевает
успешное выполнение, а в данном случае мы имеем обратную ситуацию.
Данное противоречие может ввести пользователей в заблуждение

```py
@router.post("/", response_model=VacancyRead, status_code=status.HTTP_201_CREATED)
async def create_vacancy_endpoint(
    payload: VacancyCreate, session: AsyncSession = Depends(get_session)
) -> VacancyRead:
    if payload.external_id is not None:
        existing = await get_vacancy_by_external_id(session, payload.external_id)
        if existing:
            return JSONResponse(
                status_code=status.HTTP_200_OK,
                content={"detail": "Vacancy with external_id already exists"},
            )
    return await create_vacancy(session, payload)
```

**Решение 1**
При конфликте выбрасывать ошибку, как это делается в других обработчиках
```py
...
if existing:
    raise HTTPException()
...
```

**Решение 2**
Использовать статус BAD_REQUEST, с понятным комментарием


## 6. Обработчик /parse/ не даёт понять природу ошибки при её срабатывании

**Проблема**
Из-за текущей реализации функции parse_and_store, которая возвращает
код или число 0 при выбросе исключений, то для пользователя апи
любые исключения будут неразличимы. Я считаю это неудобной архитектурой, поэтому сосчитал за баг.

```py
# в parse_and_store
except (httpx.RequestError, httpx.HTTPStatusError) as exc:
    logger.exception("Ошибка парсинга вакансий: %s", exc)
    return 0
```

**Решение**
Пробрасывать исключения к обработчику и добавлять контекст ошибки в ответ,
если исключение было

![Скриншот](./assets/image.png)


## 7. Проведём дополнительный анализ багов с помощью ии инструментов. (я не реализовывал данные решения в проекте)

1. **Логика upsert_external_vacancies при отсутствии external_id**

existing_ids = {} в upsert_external_vacancies — логический баг с типом коллекции.

existing_ids = {} — это dict, а не set. Работает только потому, что словарь пустой, и ext_id in existing_ids всегда False. Формально это типовой баг (подмена множества на словарь), который легко сломают будущими изменениями.

```py
external_ids = [
    payload["external_id"] for payload in payloads if payload["external_id"]
]
if external_ids:
    existing_result = await session.execute(
        select(Vacancy.external_id).where(
            Vacancy.external_id.in_(external_ids)
        )
    )
    existing_ids = set(existing_result.scalars().all())
else:
    existing_ids = set()
```

**Решение**
Инициализировать `existing_ids` пустым множеством, а не словарём, чтобы
явно сохранить корректный тип коллекции для последующей проверки
`ext_id in existing_ids` и избежать скрытых ошибок при модификации кода.


2. **Потенциальная утечка ресурсов в парсере (не закрывается HTTP‑клиент)**

Не закрывается httpx.AsyncClient в parse_and_store — баг управления ресурсами.

```py
timeout = httpx.Timeout(10.0, read=20.0)
async with httpx.AsyncClient(timeout=timeout) as client:
    page = 1
    while True:
        payload = await fetch_page(client, page)
        ...
```

**Решение**
Использовать контекстный менеджер `async with` для клиента httpx, чтобы
гарантировать освобождение сетевых ресурсов (закрытие соединений) при
любом исходе выполнения функции, в том числе при возникновении ошибок.