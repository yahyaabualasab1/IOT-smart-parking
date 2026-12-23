# Smart Parking backend

Python 3.12, FastAPI, SQLAlchemy, SQLite and Alembic. Application sources belong in
`backend/app`, never inside `.venv`. Run commands below from `backend` with the
existing virtual environment active.
For camera uploads and camera tests, install the dependency using the Windows setup below.

```powershell
python -m alembic upgrade head
python -m alembic current
python -m uvicorn app.main:app --reload
python -m pytest -q
```

Swagger: <http://127.0.0.1:8000/docs>. The default database is the existing
`backend/smart_parking.db`. Startup does not migrate or seed. The managed timeout
worker starts automatically and periodically expires pending authorizations and
logical gate commands. It never changes physical parking-space sensor records.
Alembic owns schema changes; `python seed.py` ensures P1-P4 exist and removes
P5-P6 if they are present.

## Configuration

Settings are validated at startup; environment changes require a server restart.

| Environment variable | Default | Meaning |
| --- | --- | --- |
| `PARKING_ENV` | `production` | `development`, `test`, or `production`; simulation exists only in development |
| `PARKING_DATABASE_URL` | Absolute URL for `backend/smart_parking.db` | SQLite URL shared by application and Alembic |
| `PARKING_ENTRY_TIMEOUT_SECONDS` | `300` | Positive pending-entry authorization lifetime |
| `PARKING_HOURLY_RATE` | Unset | Optional nonnegative decimal rate; unset means no fee (`null`) |
| `PARKING_GRACE_SECONDS` | `0` | Nonnegative seconds deducted from billable duration |
| `PARKING_AUTH_PRINCIPALS` | `[]` | JSON list of named principals, roles and SHA-256 token digests; empty means protected APIs are locked |
| `PARKING_TIMEOUT_WORKER_ENABLED` | `true` | Run the lifespan-managed periodic worker |
| `PARKING_TIMEOUT_CHECK_INTERVAL_SECONDS` | `15` | Seconds between sequential sweeps |
| `PARKING_RECONCILIATION_SENSOR_MAX_AGE_SECONDS` | `30` | Maximum age of EMPTY evidence at reconciliation |
| `PARKING_GATE_COMMAND_TTL_SECONDS` | `30` | Logical command lifetime, at most 300 seconds |
| `PARKING_CAMERA_ANPR_MODE` | Unset | `REAL`, `MOCK` (development/test), or `DISABLED` |
| `PARKING_CAMERA_MOCK_ENABLED` | `false` | Legacy fallback when no explicit ANPR mode is set |
| `PARKING_CAMERA_ANPR_MIN_CONFIDENCE` | `0.85` | Minimum OCR confidence for authorization |
| `PARKING_CAMERA_ANPR_CHARACTERS` | `ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789` | Accepted characters after normalization |
| `PARKING_CAMERA_ANPR_PLATE_PATTERN` | `[A-Z0-9]{4,12}` | Python regex that must match the entire normalized plate |
| `PARKING_CAMERA_MAX_BYTES` | `2000000` | Maximum JPEG body bytes, capped at 10,000,000 |
| `PARKING_CAMERA_MAX_WIDTH` | `1600` | Maximum JPEG width in pixels, capped at 4096 |
| `PARKING_CAMERA_MAX_HEIGHT` | `1200` | Maximum JPEG height in pixels, capped at 4096 |

See [.env.example](.env.example). Configuration uses environment variables; a
`.env` file is loaded only when explicitly passed to Uvicorn:

```powershell
Copy-Item .env.example .env
# Provision credentials as described below, then edit the local .env.
python -m uvicorn app.main:app --env-file .env --reload
```

The configured local development environment can instead be started from
`backend` with `python run_dev.py`. This launcher loads `backend/.env` explicitly,
binds only to `127.0.0.1:8000`, enables reload for application sources, and refuses
to use `smart_parking.db`. It requires development mode, a separate SQLite
database, and credentials for all four roles. Its `.env` values take precedence
over inherited `PARKING_*` settings so a stale terminal cannot select production.

Local client credentials are stored only in the ignored `.env` variables
`PARKING_DEV_ADMIN_TOKEN`, `PARKING_DEV_OPERATOR_TOKEN`, `PARKING_DEV_DEVICE_TOKEN`
and `PARKING_DEV_VIEWER_TOKEN`. These are for local API clients; authentication
uses the corresponding hashes in `PARKING_AUTH_PRINCIPALS`. Do not display these
variables, copy them into commands, or include them in logs. Read the file directly
inside a local client when supplying authorization headers.

For Alembic/seed, export the same `PARKING_DATABASE_URL` into the terminal before
running commands; these scripts do not automatically read `.env`. Never commit
`.env`, raw tokens or database backups. The repository ignore rules exclude them.

## Authentication and permissions

Protected APIs require `Authorization: Bearer <token>`. No default password or
token exists. Provision independent high-entropy opaque tokens for each caller;
only SHA-256 digests are stored in environment configuration. Digests are compared
with `hmac.compare_digest`; the application neither stores nor returns raw tokens.
Bearer tokens must be 32-1024 characters. Use TLS when deploying outside localhost.

Generate independent tokens with `secrets.token_urlsafe(48)` in a local setup
script that writes them directly to an ignored `.env` file or a client secret
store. Compute each token's digest with `hashlib.sha256(token.encode()).hexdigest()`.
Do not print token values or place them in command arguments or logs. The local
development credentials have been provisioned in the private `.env` file.

Set `PARKING_AUTH_PRINCIPALS` to a JSON array, for example the following structure,
replacing the digest placeholder with the generated **digest**, never the token:

```text
[{"name":"local-admin","role":"admin","token_sha256":"<64 lowercase hex characters>"}]
```

When placing JSON in `.env`, quote the entire value with single quotes. Names and
digests must be unique. Invalid configuration fails validation at startup.
Use Swagger's **Authorize** button to supply the raw token. Rotation/revocation
means changing the environment configuration and restarting every app worker.
There is no password-login, token-issuance API or external identity provider yet.

| Role | Permissions |
| --- | --- |
| `viewer` | Read vehicles, sessions and logical gate states |
| `operator` | Viewer access plus entry/exit authorization and issuing logical gate commands |
| `device` | Passage confirmation, polling pending gate commands and acknowledging commands |
| `admin` | Read, authorize, operate logical gates, manage exceptions and run development simulation |
| `camera` | Upload captures for its own configured entrance or exit identity |

`/`, `/health`, parking-space reads and availability stay public and retain their
existing response formats. Vehicle/session reads now require authentication to
protect plate and visit information. Simulation requires both development mode
and admin credentials; it remains absent in production and test environments.
Unauthenticated protected requests return `401` with `WWW-Authenticate: Bearer`;
an authenticated caller with the wrong role gets `403`. No role can override
availability rules, open-session uniqueness or physical reconciliation evidence.
`GET /api/v1/auth/me` returns the authenticated principal name and role only.

For the P1 demo set `PARKING_TIERED_ILS=true`. This overrides the hourly rate
and grace period. The minimum is ₪5 through one hour inclusive. Up to two
hours costs ₪7 total, then each additional started hour adds ₪5.

With this option disabled, the optional fee is prorated per second after the grace period, rounded to two
decimal places using `ROUND_HALF_UP`. For example, 3,660 seconds with a 60-second
grace period at 12.00/hour costs 12.00. Currency is deployment-defined; no payment
processing is implemented. The policy effective at confirmed exit is used once;
repeated exit events preserve the original fee and timestamps.

## Availability and transactions

Physical sensor state and logical reservation are separate. A space is available
only when its sensor is `EMPTY`, operational status is `ACTIVE`, and no open
session reserves it. `UNKNOWN` and `OCCUPIED` are never assignable. A physically
empty space with a pending, active, exiting or exception session is reserved.

After a completed exit, an `EMPTY` reading must be strictly newer than the most
recent confirmed exit timestamp for that space. An old empty reading cannot
release the space; occupied/unknown readings keep it unavailable. Sensor updates
never change session state. Passage confirmations never fabricate sensor readings.
Availability responses include the sensor state, reservation flag, decision and
reason, such as `RESERVED`, `SENSOR_UNKNOWN`, or `AWAITING_EMPTY_CONFIRMATION`.

Every business command and sensor update uses a fresh SQLAlchemy Session and
SQLite `BEGIN IMMEDIATE` before reading state. Availability checks, vehicle lookup,
reservation and commit occur under the same database writer lock. This serializes
competing writers across connections/processes, with the existing partial unique
indexes as a second safeguard. Lock timeout returns `503 DATABASE_BUSY` with
`Retry-After: 1`; clients can retry. Failed commands roll back all writes, except
deliberate transitions into `EXCEPTION` and append-only rejected-reconciliation
audit entries, which commit before reporting the conflict.
GET availability is advisory; only entry authorization reserves a space.

## Session workflow

```text
authorize entry -> PENDING_ENTRY -> confirm entrance passage -> ACTIVE
ACTIVE -> authorize exit -> PENDING_EXIT -> confirm exit passage -> COMPLETED
PENDING_ENTRY past deadline -> EXCEPTION (continues holding vehicle and space)
```

- Entry normalizes the plate, rejects any existing open session, selects the
  first safely available space, and creates a pending reservation atomically.
  Authorization sets `authorized_at`; `entry_at` remains null until passage.
- Exit authorization requires a confirmed entry and retains the reservation.
  A repeated exit authorization while already pending exit is safe.
- Exit confirmation sets `exit_at`, elapsed whole seconds in `parking_duration`,
  optional `fee`, and `COMPLETED`. Physical availability still requires a fresh
  empty sensor report. A repeated confirmation does not recalculate anything.
- Passage requests require both session ID and matching normalized plate.
  Replays target the original visit, including after the vehicle starts a later
  session. Entry retries after exit authorization/completion do not rewind state.
- Open states are `PENDING_ENTRY`, `ACTIVE`, `PENDING_EXIT`, and `EXCEPTION`.
  Only `COMPLETED` and `CANCELLED` release the logical assignment. Existing
  constraints continue to reject duplicate vehicle/space assignments.
- Expired entry confirmation/authorization moves the affected session into
  `EXCEPTION` and returns `409 ENTRY_TIMEOUT`. The automatic worker and explicit
  admin expiration command sweep all expired pending entries, including those
  receiving no further events. Repeated sweeps are safe; active sessions are not
  expired by this command. `exception_at` records when uncertainty was detected.
- No automatic cancellation is inferred from an empty sensor. A vehicle may have
  passed the entrance without confirmation. Exceptions require explicit admin
  reconciliation, described below. Invalid/missing entry timestamps also hold resources
  in `EXCEPTION` rather than creating a negative duration or releasing a space.

## APIs

Existing `/`, `/health`, `/api/v1/spaces`, `/api/v1/spaces/{space_id}`,
`/api/v1/vehicles`, `/api/v1/sessions`, `/api/v1/sessions/active`, and
`/api/v1/sessions/{session_id}` remain available. The active list includes all
four open states. Existing missing-space/session errors retain their original
`{"detail": "..."}` format.

| Method | Path | Request / response |
| --- | --- | --- |
| GET | `/api/v1/parking/availability` | List physical/logical availability for all spaces |
| POST | `/api/v1/entry/authorize` | Plate request; `201` pending session |
| POST | `/api/v1/entry/confirm` | Passage request; `200` session |
| POST | `/api/v1/exit/authorize` | Plate request; `200` pending-exit session |
| POST | `/api/v1/exit/confirm` | Passage request; `200` completed session |
| POST | `/api/v1/parking/expire-pending-entries` | No body; `200` list of sessions moved to exception |

Plate request: `{"plate_number": "ab-123"}`. Plates normalize to uppercase ASCII
letters/digits (1-20 characters), removing whitespace and hyphens. The same
normalization is used by the model, APIs and services; raw unnormalized database
writes are rejected by the existing database check.

Passage request: `{"session_id": "<id returned by authorization>", "plate_number": "AB123"}`.
Clients cannot supply event timestamps, desired session states, fees or assigned
spaces. Request schemas reject extra fields. Vehicle/session and new workflow
response timestamps use UTC offsets consistently; legacy space timestamps without
offsets also represent UTC. Fees serialize as decimal strings or `null`.

New workflow and simulation errors consistently use:

```json
{"error": {"code": "PARKING_FULL", "message": "No safely available parking space", "details": null}}
```

`404`: unknown vehicle/session/space. `409`: full lot, duplicate/open session,
plate mismatch, invalid state, expired authorization or invalid event order.
`422`: invalid request, plate or sensor state (validation details included).
`503`: retryable SQLite contention. Unexpected errors return `500 INTERNAL_ERROR`
without exposing internals; their transaction is rolled back.

## Automatic timeout worker

FastAPI lifespan starts one sequential asyncio worker per app instance. It sweeps
immediately and then every configured interval, running synchronous database work
in a thread. It uses its own short-lived SQLAlchemy Sessions, never request-scoped
sessions. Repeated starts/stops are safe. Shutdown signals the loop and waits for
any in-flight database sweep to complete before closing the task; it does not
cancel a thread midway through a transaction. Failed sweeps are logged and retried.

Multiple server processes may each run a worker. SQLite writer locking and
state-conditional processing ensure an expired pending entry changes to exception
only once; no leader election or automatic reservation release is needed. Tests
inject isolated session factories or explicitly disable the worker. It can be
disabled for maintenance with `PARKING_TIMEOUT_WORKER_ENABLED=false`.

## Exception reconciliation and audit

All endpoints below require an admin token:

| Method | Path | Meaning |
| --- | --- | --- |
| GET | `/api/v1/admin/exceptions` | Unresolved EXCEPTION sessions, including `exception_at` |
| POST | `/api/v1/admin/exceptions/{session_id}/reconcile` | Explicitly cancel a verified offsite vehicle's exception |
| GET | `/api/v1/admin/reconciliation-audits` | Append-only reconciliation history |

Reconciliation request:

```json
{
  "request_id": "unique-operator-request-id",
  "reason": "Operator inspected the space and verified the vehicle is offsite",
  "confirmed_vehicle_offsite": true
}
```

A reason of 10-2000 characters and an explicit JSON boolean are required. The
service atomically verifies EXCEPTION status, the administrator's confirmation,
`EMPTY` physical state, and a recent sensor observation strictly after exception,
entry/exit and authorization timestamps. It rejects future sensor timestamps,
conflicting open vehicle/space assignments and pending gate commands. Operational
status is never changed; an inactive space remains unavailable after reconciliation.

Successful resolution changes only the session to `CANCELLED`. It does not invent
entry/exit passages, recompute fees or modify the parking-space record. Active or
occupied vehicles must not be declared offsite; they remain exceptions until an
operator investigates and can provide truthful physical evidence.

Successful and business-rejected attempts persist actor, request key, reason,
confirmation, before/after state, sensor evidence, outcome code and UTC timestamp.
Unknown session IDs are also auditable. Malformed requests and failed authentication
are rejected before a reconciliation action is created. SQLite triggers forbid
updating or deleting audit rows through application/database DML. Host/database
administrators remain outside that application-level integrity boundary.

Identical request retries return the original result without another release or
audit row. Reusing a key with changed data/actor conflicts. A rejected request
stays rejected on retry: use a new request ID after correcting evidence. Keys
must be unique across administrators. Concurrent requests cannot release twice.

## Logical gate preparation

Two gates (`entrance`, `exit`) start in logical `UNKNOWN`. These states and ACKs
are controller-facing bookkeeping, **not verified physical barrier position**.
`GateCommandPort` defines the reusable service boundary for a future transport;
`PhysicalSafetyInterlock` separately describes device-local movement checks.
No transport or interlock implementation, MQTT connection or hardware actuation
exists. Obstruction sensing, emergency stops and physical movement remain future
device responsibilities; server authorization never certifies safe movement.

| Method | Path | Role |
| --- | --- | --- |
| GET | `/api/v1/gates` | Viewer/operator/admin |
| POST | `/api/v1/gates/{gate_id}/commands` | Operator/admin |
| GET | `/api/v1/gates/{gate_id}/commands/pending` | Device/admin |
| GET | `/api/v1/gates/commands/{command_id}` | Operator/device/admin |
| POST | `/api/v1/gates/commands/{command_id}/ack` | Device/admin |

Command request: `{"idempotency_key":"unique-command-key","action":"OPEN","session_id":"<authorized-session-id>"}`.
`CLOSE` must omit `session_id`; an OPEN requires a live `PENDING_ENTRY` session for
the entrance or `PENDING_EXIT` with confirmed entry for the exit. A command's TTL
cannot outlive entry authorization. Gate opening creates no session or passage.

Commands persist UUID, actor, gate/session IDs, idempotency key, creation/expiration
times and status (`PENDING`, `ACKNOWLEDGED`, `REJECTED`, `EXPIRED`). A partial unique
index permits at most one pending command per gate. Same-key/same-payload retries
return the original command; changed payload/actor conflicts. Issuing a command
sets logical state UNKNOWN until acknowledged.

ACK body: `{"accepted":true}` or `{"accepted":false}`. A valid accepted command
updates logical state to OPEN/CLOSED; rejection leaves UNKNOWN. Identical ACKs
preserve the first outcome and timestamps, including after a newer command.
Opposite ACKs conflict. Late ACKs cannot revive expired commands. The automatic
worker expires commands, and polling/ACK/issuance also check deadlines. Pending
polling and accepted OPEN acknowledgements recheck session authorization, so
invalidated sessions cannot authorize stale commands. All checks are atomic.
An ACK neither confirms vehicle passage nor clears a physical reservation.

## Development simulation

Use a separate database to avoid changing existing parking records:

```powershell
$env:PARKING_ENV = "development"
$env:PARKING_DATABASE_URL = "sqlite:///./smart_parking_dev.db"
$env:PARKING_HOURLY_RATE = "12.00"
$env:PARKING_GRACE_SECONDS = "60"
python -m alembic upgrade head
python seed.py
python -m uvicorn app.main:app --reload
```

Simulation routes are absent from routing and OpenAPI outside development
and return `404`. In development, supply an admin token provisioned above.
They call the same transaction-protected business services.

| Method | Development-only path | Request |
| --- | --- | --- |
| PUT | `/api/v1/simulate/spaces/{space_id}/sensor` | `{"sensor_status": "EMPTY"}` (`EMPTY`, `OCCUPIED`, `UNKNOWN`) |
| POST | `/api/v1/simulate/entry/arrival` | Plate request |
| POST | `/api/v1/simulate/entry/passage` | Passage request |
| POST | `/api/v1/simulate/exit/arrival` | Plate request |
| POST | `/api/v1/simulate/exit/passage` | Passage request |
| POST | `/api/v1/simulate/gates/{direction}/crossing-clear/{open_command_id}` | No body. Requires the gate's current acknowledged OPEN and its session's confirmed passage. Issues a logical CLOSE. |

In Swagger, report P1 `EMPTY`, simulate arrival, save the session ID, confirm
entrance passage, report `OCCUPIED`, authorize exit, confirm exit passage, then
report `EMPTY` again. Availability remains false until the final sensor report.
All new spaces start `UNKNOWN`, so arrival before an empty report returns full.
Sensor timestamps use server reception time; clients cannot backdate reports.

To return to the normal database and production mode in this terminal:

```powershell
Remove-Item Env:PARKING_DATABASE_URL -ErrorAction SilentlyContinue
$env:PARKING_ENV = "production"
```

## Camera integration and Phase 3.2 ANPR

The entrance and exit ESP32-CAM modules will each send a JPEG over Wi-Fi and
HTTP to the laptop. The laptop validates the JPEG with Pillow, runs the ANPR
interface, and applies the existing parking rules for P1–P4. The ESP32-PARK
ultrasonic sensors still provide parking space status. The ESP32-GATE pilot is
separate from this API and has no transport connected in Phase 3.2.

| Camera principal | POST path |
| --- | --- |
| `cam-entrance-01` | `/api/v1/cameras/entrance/capture` |
| `cam-exit-01` | `/api/v1/cameras/exit/capture` |

Send raw JPEG bytes with `Content-Type: image/jpeg`, `Authorization: Bearer <token>`,
`X-Camera-Id: <principal name>`, and `X-Capture-Id: <client-generated UUID>`.
Provision a distinct `camera` principal and bearer token for each name using
`PARKING_AUTH_PRINCIPALS`. A token for one camera cannot upload as the other or
confirm a passage or gate ACK. Reuse the client UUID on a network retry. A UUID
already received by that camera gets `409 DUPLICATE_CAPTURE` with the original
server capture ID. A new observation needs a new UUID. The receipt commits before
OCR so concurrent retries cannot run recognition twice. If the process stops
after recording the receipt, review the session/gate state before sending a
fresh observation. Retrying its original UUID still returns the duplicate result.

A processed JPEG returns its server capture ID, camera ID, UTC timestamp and
recognition result (plate, confidence, status, source, `processing_ms` and UTC
recognition timestamp). JPEG bytes are held in memory during processing. The
receipt stores IDs and timestamps. Authorized plates are handled by the existing
vehicle/session tables in the selected database.

- `REAL` reads image pixels and returns `source: real`. Leave out `X-Mock-Plate`;
  supplying it returns `403`.
- `MOCK` accepts a synthetic plate in `X-Mock-Plate` and reports simulated
  confidence. Omitting the header simulates `NO_MATCH`. Production rejects
  this mode, and local mock uploads require a database separate from production.
- `DISABLED` reports `UNAVAILABLE`. It is the default unless the legacy
  `PARKING_CAMERA_MOCK_ENABLED` flag is true. An explicit mode takes precedence.

A successful capture returns `201`. When a plate is accepted, the response also
contains the pending parking session and logical OPEN command. Business refusals
retain the capture and recognition fields and supply `authorization_error` with
the existing status and code, such as `409 PARKING_FULL`. Invalid credentials,
images or duplicates use the standard `error` envelope. The backend makes no
passage or crossing-clear assertion from a capture. In development, acknowledge
the logical OPEN, send a separate simulated passage, and then send the explicit
crossing-clear event. Only that last step issues a simulated logical CLOSE.
Results with status `NO_MATCH`, `LOW_CONFIDENCE`, `AMBIGUOUS`, or `UNAVAILABLE`
contain no authorized session or gate command.

### How REAL recognition works

OpenCV decodes the JPEG, converts it to grayscale, reduces noise with a
bilateral filter, and uses local contrast and edge detection to find plausible
single-line rectangular regions. It crops and straightens up to four
candidates before passing them to the bundled PP-OCRv6 small recognition model
in RapidOCR. ONNX Runtime runs it on the CPU. Each server process reuses its
model after the first candidate. The request runs in FastAPI's worker pool and
OCR runs outside the SQLite write transaction.

The default format accepts 4–12 uppercase ASCII letters/digits after the
existing normalization removes whitespace and hyphens and normalizes case.
Use `PARKING_CAMERA_ANPR_CHARACTERS` and `PARKING_CAMERA_ANPR_PLATE_PATTERN` to
limit the accepted set and format. For instance, the pattern
`(?:[A-Z]{2}[0-9]{4}|[0-9]{7,8})` accepts either of two formats. The pipeline
does not replace lookalike characters or fill missing characters. Two different
accepted readings from the same photo produce `AMBIGUOUS`. Confidence is the
model's score, and is not a measured probability that a plate is correct.

### Windows setup for REAL ANPR

Use the existing Python 3.12 environment. The package installation downloads
the RapidOCR wheel with its pretrained models and installs OpenCV and the CPU
ONNX Runtime in a separate temporary dependency directory. The server uses the
bundled recognition model locally, with no runtime model download.

```powershell
Set-Location 'C:\Users\lenovo\Desktop\IOT_project\smart-parking\backend'
$env:PYTHONPATH = Join-Path $env:TEMP 'smart-parking-phase32-deps'
.\.venv\Scripts\python.exe -m pip install --target $env:PYTHONPATH -r requirements-anpr.txt
.\.venv\Scripts\python.exe evaluate_anpr.py
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe ..\simulator\prepare_camera_demo.py --mode real
$env:PARKING_DATABASE_URL = 'sqlite:///./smart_parking_anpr_dev.db'
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe seed.py
.\.venv\Scripts\python.exe run_dev.py --env-file .env.camera-real
```

In a second PowerShell window from `backend`, first mark P1 `EMPTY` via
`PUT /api/v1/simulate/spaces/P1/sensor` with `{"sensor_status":"EMPTY"}` in
[Swagger](http://127.0.0.1:8000/docs). Use the demo admin credential from
`.env.camera-real` locally in Swagger. Then send the entrance image:

```powershell
.\.venv\Scripts\python.exe ..\simulator\camera_sim.py entrance ..\simulator\anpr_samples\frontal.jpg --env-file .env.camera-real
```

ACK the entrance OPEN with `POST /api/v1/gates/commands/{command_id}/ack` and
`{"accepted":true}`. Post the returned session ID and `AB1234` to
`/api/v1/simulate/entry/passage`. Send
`POST /api/v1/simulate/gates/entrance/crossing-clear/{open_command_id}` with the
original OPEN ID, then ACK the returned logical CLOSE. Send the exit image:

```powershell
.\.venv\Scripts\python.exe ..\simulator\camera_sim.py exit ..\simulator\anpr_samples\frontal.jpg --env-file .env.camera-real
```

For exit, ACK OPEN and confirm the same session at `/api/v1/simulate/exit/passage`.
Send the exit crossing-clear event using the exit OPEN command ID, then ACK CLOSE.
Report a fresh P1 `EMPTY` sensor state after exit. The simulator prints the plate,
confidence, authorization, space and logical command on stderr, with the JSON
response on stdout. Credentials are read from its private file or environment.

### Measured CPU OCR results

The [sample manifest](../simulator/anpr_samples/manifest.json) and the seven JPEGs
are fictional scenes generated with
[`generate_anpr_samples.py`](../simulator/generate_anpr_samples.py). The table
records one Windows Python 3.12 run of `evaluate_anpr.py` with RapidOCR 3.10.0,
OpenCV 4.14.0.94 and ONNX Runtime 1.32.0. First inference includes model loading.

| JPEG | Plate drawn | Expected read | Real output | Confidence | Time (ms) |
| --- | --- | --- | --- | ---: | ---: |
| frontal | AB1234 | AB1234 | AB1234 | 0.99998 | 4348.78 |
| alternate | 73K5291 | 73K5291 | 73K5291 | 0.99998 | 43.74 |
| angled | ZX4821 | ZX4821 | ZX4821 | 0.99996 | 31.88 |
| low_light | MN7256 | MN7256 | MN7256 | 0.99997 | 34.65 |
| blurred | CF6920 | CF6920 | CF6920 | 0.99994 | 25.67 |
| unreadable | QP5826 | Reject | NO_MATCH | — | 5.37 |
| no_plate | — | Reject | NO_MATCH | — | 5.09 |

All five readable samples matched and both negative samples were rejected.
These controlled scenes do not measure accuracy on road images. The detector
can miss small or obscured plates and plates with weak borders, glare, sharp
angles, severe blur or multiple lines. Rectangular signs can resemble plates.
Formats and acceptance thresholds should be checked against representative
images before using a camera for parking decisions.

For `UNAVAILABLE`, check that the server starts with the dependency directory in
`PYTHONPATH`, then run `evaluate_anpr.py` in the same shell. For `NO_MATCH` or
`LOW_CONFIDENCE`, check the crop visibility, lighting and configured format.
For a recognized plate with `PARKING_FULL`, review the sensor state and open
reservations. For `403 MOCK_ANPR_DISABLED` in REAL mode, omit `--mock-plate`.

### Windows setup for a MOCK camera demo

Run from `smart-parking/backend`. The install below uses a separate dependency
directory so the existing `.venv` stays untouched. The setup creates a private
`.env.camera` with fresh tokens and a synthetic JPEG in the temporary directory.
It reuses the camera demo configuration on subsequent runs.

```powershell
$env:PYTHONPATH = Join-Path $env:TEMP 'smart-parking-phase31-deps'
.\.venv\Scripts\python.exe -m pip install --target $env:PYTHONPATH -r requirements-camera.txt
.\.venv\Scripts\python.exe ..\simulator\prepare_camera_demo.py
$env:PARKING_DATABASE_URL = 'sqlite:///./smart_parking_camera_dev.db'
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe seed.py
.\.venv\Scripts\python.exe run_dev.py --env-file .env.camera
```

In another PowerShell window, from `backend`, first report P1 `EMPTY`:

```powershell
@'
from dotenv import dotenv_values
from urllib.request import Request, urlopen
token = dotenv_values(".env.camera")["PARKING_DEV_ADMIN_TOKEN"]
request = Request("http://127.0.0.1:8000/api/v1/simulate/spaces/P1/sensor",
                  data=b'{"sensor_status":"EMPTY"}', method="PUT",
                  headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
with urlopen(request) as response:
    print(response.read().decode())
'@ | .\.venv\Scripts\python.exe -
$jpeg = Join-Path $env:TEMP 'parking-demo.jpg'
.\.venv\Scripts\python.exe ..\simulator\camera_sim.py entrance $jpeg --env-file .env.camera --mock-plate DEMO123
```

At [local Swagger](http://127.0.0.1:8000/docs), authorize with the private demo
admin token from `.env.camera`. ACK the entrance OPEN using
`POST /api/v1/gates/commands/{command_id}/ack` with `{"accepted":true}`, and post
`{"session_id":"<session.id>","plate_number":"DEMO123"}` to
`/api/v1/simulate/entry/passage`. Post the entrance crossing-clear event with the
original OPEN command ID, then ACK the returned CLOSE. Run the exit camera:

```powershell
.\.venv\Scripts\python.exe ..\simulator\camera_sim.py exit (Join-Path $env:TEMP 'parking-demo.jpg') --env-file .env.camera --mock-plate DEMO123
```

ACK the exit OPEN, post `/api/v1/simulate/exit/passage` for the same session,
post the exit crossing-clear event, then ACK its CLOSE. Report a fresh `EMPTY`
sensor state after exit before expecting the space to be available again.
For other setups configure the simulator with `PARKING_CAMERA_BACKEND_URL` and
`PARKING_CAMERA_ENTRANCE_TOKEN` / `PARKING_CAMERA_EXIT_TOKEN`. An explicit
`--backend-url` overrides the environment, which overrides the private env file.

## Migrations and verification

`0001_parking_spaces` creates or validates/adopts the legacy table without
rewriting its rows. Unexpected schemas are rejected. `0002_vehicles_sessions`
adds vehicles, sessions, foreign keys, checks and partial unique indexes. The
baseline cannot be downgraded automatically. Migrations run online.

`0003_backend_hardening` adds nullable `exception_at`, append-only reconciliation
audits, logical gates and persistent commands. It seeds only the two new gate
records, preserving all existing parking spaces, vehicles and session fields.
`0004_camera_captures` adds the receipt table without modifying existing rows.
`0005_mqtt_telemetry` adds a nullable MQTT receipt time to each space and an
event receipt table. The migration preserves existing spaces, sessions and
camera captures. MQTT remains disabled by default.
No earlier migration was edited. Back up the database, migrate before server
startup, then check:

```powershell
python -m alembic current
python -m alembic check
python -m pytest -q
```

Use the Phase 3.2 `PYTHONPATH` described above to run the entire suite including
real model tests. `python -m pytest -q -m ocr` runs the real OCR tests separately;
`python -m pytest -q -m "not ocr"` runs the regression and mocked policy tests.
The real tests are skipped when OCR dependencies are absent. The standalone
`evaluate_anpr.py` runs the seven real cases without a database.

Tests migrate isolated temporary SQLite databases, override application database
dependencies, and never mutate the application database. They cover existing
routes/models/migrations, lifecycle and pricing, all open-state conflicts, full
and unknown lots, reservations with empty sensors, simultaneous arrivals and
passage retries, invalid plates/states, timeout exceptions, rollback, SQLite lock
errors, authentication/role failures, audited reconciliation, gate command/ACK
idempotency and expiry, concurrent requests, worker lifecycle/retry/shutdown and
simulation being disabled outside development. Database backups and
the pre-milestone parking-space snapshot are stored under `backend/backups`.

## Current limits

- SQLite serializes writers; sustained contention returns a retryable error.
- Bearer credentials are provisioned/rotated through environment configuration;
  external identity management, password login and per-device cryptographic event
  signatures are not implemented. Deploy behind TLS and provision real credentials.
- Reconciliation supports verified-offsite cancellation only. Restoring an active
  visit or reconstructing missing passages/fees requires a future audited workflow.
- Sensor reports and ACKs are assertions from trusted authenticated development
  or device callers; no physical hardware safety or payment processing exists.
- Camera input is still a JPEG sent over HTTP. Phase 4 uses MQTT for local
  simulated parking and gate controllers. Continuous vehicle detection,
  frontend and physical hardware integration remain outside this phase.

## Phase 4 local MQTT

The camera simulator keeps its existing HTTP JPEG upload and REAL ANPR flow.
MQTT transports ultrasonic states, LED instructions, logical gate commands,
gate acknowledgements and controller heartbeats. The backend still decides
availability and authorizes gates. SQLite is the source of pending gate
commands, so a restarted backend can dispatch commands still valid after
reconnecting. An acknowledgement records only the controller's response.
Passage and crossing-zone-clear are explicit, separate development HTTP events.
Expiration, disconnect and OCR never issue a close command.

### Native Windows setup

If Mosquitto is missing, use the Windows x64 installer from the
[Eclipse Mosquitto download page](https://mosquitto.org/download/). Run it
yourself before the commands below. Port 1883 is the default. On the Phase 4
test computer the existing Windows service already uses 1883, so the isolated
authenticated broker used 18883. The commands below use 18883 and leave the
Windows service untouched. On a computer with free port 1883, leave out
`--port 18883`. A client and its broker must use the same port.

**Terminal 1 — dependencies, private profile, and native broker**

```powershell
Set-Location 'C:\Users\lenovo\Desktop\IOT_project\smart-parking\backend'
$env:PYTHONPATH = Join-Path $env:TEMP 'smart-parking-phase4-deps'
.\.venv\Scripts\python.exe -m pip install --target $env:PYTHONPATH -r requirements-mqtt.txt
.\.venv\Scripts\python.exe ..\simulator\prepare_mqtt_demo.py --port 18883
& 'C:\Program Files\mosquitto\mosquitto.exe' -c .\.mqtt-dev\mosquitto.conf
```

The script generates an ignored `.env.mqtt` and `.mqtt-dev` directory with
independent credentials for `parking-backend`, `park-01`, and `gate-01`.
Mosquitto binds to `127.0.0.1`, requires a password, and limits each user with
[parking.acl](../mqtt/parking.acl). This listener is for local testing.
The profile uses a separate copy of the demo HTTP credentials and REAL ANPR.
Rerunning setup with the same port keeps the existing credentials.

**Terminal 2 — isolated database and backend** (from `backend`)

```powershell
$env:PYTHONPATH = Join-Path $env:TEMP 'smart-parking-phase4-deps'
$env:PARKING_DATABASE_URL = 'sqlite:///./smart_parking_mqtt_dev.db'
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe seed.py
.\.venv\Scripts\python.exe run_dev.py --env-file .env.mqtt
```

**Terminals 3 and 4 — controllers** (one command in each terminal, from `backend`)

```powershell
$env:PYTHONPATH = Join-Path $env:TEMP 'smart-parking-phase4-deps'
.\.venv\Scripts\python.exe ..\simulator\park_sim.py --env-file .env.mqtt --initial EMPTY
```

```powershell
$env:PYTHONPATH = Join-Path $env:TEMP 'smart-parking-phase4-deps'
.\.venv\Scripts\python.exe ..\simulator\gate_sim.py --env-file .env.mqtt
```

MQTT is optional. `PARKING_MQTT_ENABLED` defaults to `false` and can be enabled
in development/test. `PARKING_MQTT_HOST` must be loopback and defaults to
`127.0.0.1`, with `PARKING_MQTT_PORT=1883`. The bridge reads
`PARKING_MQTT_USERNAME` and `PARKING_MQTT_PASSWORD`. The simulators use their
own `PARKING_MQTT_PARK_PASSWORD` and `PARKING_MQTT_GATE_PASSWORD`. Sensor freshness
and heartbeat timeouts default to 15 and 10 seconds respectively
(`PARKING_MQTT_SENSOR_TIMEOUT_SECONDS`, `PARKING_MQTT_DEVICE_TIMEOUT_SECONDS`).
Use authenticated `GET /api/v1/mqtt/status` to inspect the transport and both
controllers. Existing HTTP-only demos still work with MQTT disabled.

### Topics and messages

All topics use `parking/v1`, and all JSON messages contain `"v":1`. Timestamps
are Unix UTC milliseconds. Replace the sample timestamps and IDs with current
values when testing. Topic identifiers must match the payload.

| Topic suffix | Publisher | JSON example |
| --- | --- | --- |
| `spaces/{P1..P4}/telemetry` | `park-01` | `{"v":1,"event_id":"cd8e4694-c06a-4f5b-9342-b23cd3a76bd9","device_id":"park-01","space_id":"P1","sensor_status":"EMPTY","observed_at_ms":1795840000000}` |
| `spaces/{P1..P4}/led/set` | Backend | `{"v":1,"space_id":"P1","available":true,"reason":"AVAILABLE","valid_until_ms":1795840003000}` |
| `gates/{entrance,exit}/commands` | Backend | `{"v":1,"command_id":"9d49f2c3-a3b1-48be-8ad0-7900dd8278a6","gate_id":"entrance","action":"OPEN","created_at_ms":1795840000000,"expires_at_ms":1795840030000}` |
| `gates/{entrance,exit}/ack` | `gate-01` | `{"v":1,"command_id":"9d49f2c3-a3b1-48be-8ad0-7900dd8278a6","device_id":"gate-01","gate_id":"entrance","accepted":true}` |
| `devices/{park-01,gate-01}/status` | Matching controller | `{"v":1,"device_id":"park-01","online":true}` |

The bridge and Python simulators use QoS 1. Only device status is retained;
an online snapshot retained by the broker does not count as a live heartbeat.
Fresh telemetry starts a new availability window after reconnect. An unknown,
old, future-dated or reordered report cannot release a reservation. On accepting
an observation, SQLite prunes event IDs older than 10 minutes, longer than the
maximum accepted reading age. Publish a new UUID for each new observation and
reuse it on retry.
Gate commands are never retained. Controllers validate expiration and deduplicate
commands in memory. The LED instruction is a short lease; green expires unless
the backend refreshes it. Keep device and backend clocks synchronized.

### Manual camera and gate cycle

Use a fifth terminal from `backend` and open
[Swagger](http://127.0.0.1:8000/docs) with the private demo admin token. Confirm
both devices show online and P1–P4 are available. Upload the entrance image:

```powershell
.\.venv\Scripts\python.exe ..\simulator\camera_sim.py entrance ..\simulator\anpr_samples\frontal.jpg --env-file .env.mqtt
```

1. Observe the entrance OPEN and wait until its command reports `ACKNOWLEDGED`.
   At `POST /api/v1/simulate/entry/passage`, send
   `{"session_id":"<returned session ID>","plate_number":"AB1234"}`.
2. Send `POST /api/v1/simulate/gates/entrance/crossing-clear/<OPEN command ID>`.
   The gate simulator receives CLOSE and acknowledges it. In the parking
   terminal, enter `P1 OCCUPIED` and observe the LED and sensor status.
3. Upload the exit image below. Wait for the exit OPEN acknowledgement. Post
   the same session and plate to `/api/v1/simulate/exit/passage`, then post
   `/api/v1/simulate/gates/exit/crossing-clear/<exit OPEN command ID>`.
4. After the exit CLOSE acknowledgement, enter `P1 EMPTY` in the parking
   terminal. A fresh post-exit observation makes P1 available again.

```powershell
.\.venv\Scripts\python.exe ..\simulator\camera_sim.py exit ..\simulator\anpr_samples\frontal.jpg --env-file .env.mqtt
```

### Wokwi sketches

The GPIO assignments and diagrams come from the original
[ESP32-PARK project](https://wokwi.com/projects/481691002013007873) and
[ESP32-GATE project](https://wokwi.com/projects/481691865405500417). Copy the
matching `sketch.ino`, `diagram.json`, and `libraries.txt` from
[`firmware/esp32-park`](../firmware/esp32-park) or
[`firmware/esp32-gate`](../firmware/esp32-gate) into a Wokwi project. PARK uses
TRIG 16/18/21/32, ECHO 34/35/36/39, red 23/26/33/13 and green 25/27/22/14.
GATE uses PWM 18 and 19, closed 0° and open 90°.

Standalone mode is the default. PARK drives the LEDs with the original local
distance rules. GATE accepts `ENTRY_OPEN`, `ENTRY_CLOSE`, `EXIT_OPEN`,
`EXIT_CLOSE`, and `STATUS` over serial.

For optional network simulation, add [mqtt_transport.h](../firmware/mqtt_transport.h)
and a private `mqtt_local.h` based on
[mqtt_local.h.example](../firmware/mqtt_local.h.example). Each project uses its
own device password and the isolated broker port. The Wokwi Public Gateway
cannot reach the local broker. Enable the
[Private IoT Gateway](https://docs.wokwi.com/guides/esp32-wifi#the-private-gateway)
and use `host.wokwi.internal` if Private Gateway is available to your account.
Use a private project for credentials. The ESP32 Wi-Fi clock must obtain time
before publishing sensor readings or accepting gate commands. The sketches use
ArduinoJson 7 and PubSubClient 2.8, plus ESP32Servo for GATE. PubSubClient
publishes telemetry, heartbeats, and ACKs at QoS 0. Periodic telemetry and a
repeated, expiring gate command let the controller recover from dropped messages.
The native broker tests used the local Python controllers; Wokwi network
connectivity was not tested.

### Automated checks

Run from `backend` without another broker using the integration test port:

```powershell
$env:PYTHONPATH = Join-Path $env:TEMP 'smart-parking-phase4-deps'
$env:PARKING_MQTT_LIVE_TEST = '1'
.\.venv\Scripts\python.exe -m pytest -q
.\.venv\Scripts\python.exe -m pytest -q -m mqtt_live
```

The live suite starts a separate authenticated Mosquitto on a free loopback
port and uses temporary SQLite databases. To select an available port, set
`PARKING_MQTT_LIVE_TEST_PORT`; to select an alternate Mosquitto installation,
set `PARKING_MOSQUITTO_EXE` to its executable. The live scenarios cover REAL
camera entry/exit, LEDs, capacity, invalid plates, duplicate telemetry,
anonymous/ACL restrictions, broker loss and reconnect, expiration, controller
offline state and backend restart. Without `PARKING_MQTT_LIVE_TEST=1`, the live
tests are skipped. Simulated physical states and MQTT acknowledgements are
insufficient evidence for a real barrier installation.

The Phase 4 run on Windows with native Mosquitto 2.1.4 passed 236 tests,
including both live scenarios and five MQTT tests without a broker. The
pre-change baseline passed 229 tests. Migration `0005_mqtt_telemetry` was
verified on copies of both existing databases, whose original SHA-256 hashes
remained unchanged.

## Phase 5 frontend dashboard

The dashboard is a React, TypeScript, and Vite application in
[frontend](../frontend), with Tailwind CSS, React Router and Lucide icons.
Node.js 20.19+ on the 20.x line or Node.js 22.12+ is required.  
Use Node.js LTS from [nodejs.org](https://nodejs.org/en/download/) if Node is absent.

The app loads a read-only overview through `GET /api/v1/dashboard/overview`.
Vehicle and session pages use the existing record APIs. Users sign in with
the existing access token and `GET /api/v1/auth/me`. The token lives in the
current tab's application memory. Closing or refreshing the tab requires
sign-in again. A `401` clears the current session, and a `403` reports
insufficient permissions. Viewer, operator and admin can inspect parking
and records. Command details require operator or admin, and exception review
requires admin. The dashboard has no gate actuation controls.

### Windows startup

If the Phase 4 stack is already running with WebSocket support, open the
frontend terminal below. For a fresh dashboard demo, use the following
terminals. The broker and data remain local.

**Terminal 1 — prepare the isolated MQTT demo and start Mosquitto**

```powershell
Set-Location 'C:\Users\lenovo\Desktop\IOT_project\smart-parking\backend'
$env:PYTHONPATH = Join-Path $env:TEMP 'smart-parking-phase5-deps'
.\.venv\Scripts\python.exe -m pip install --target $env:PYTHONPATH -r requirements-dashboard.txt
.\.venv\Scripts\python.exe ..\simulator\prepare_mqtt_demo.py --port 18883
& 'C:\Program Files\mosquitto\mosquitto.exe' -c .\.mqtt-dev\mosquitto.conf
```

**Terminal 2 — migrate and start the isolated backend**

```powershell
Set-Location 'C:\Users\lenovo\Desktop\IOT_project\smart-parking\backend'
$env:PYTHONPATH = Join-Path $env:TEMP 'smart-parking-phase5-deps'
$env:PARKING_DATABASE_URL = 'sqlite:///./smart_parking_mqtt_dev.db'
.\.venv\Scripts\python.exe -m alembic upgrade head
.\.venv\Scripts\python.exe seed.py
.\.venv\Scripts\python.exe run_dev.py --env-file .env.mqtt
```

**Terminals 3 and 4 — run each controller in its own window**

```powershell
Set-Location 'C:\Users\lenovo\Desktop\IOT_project\smart-parking\backend'
$env:PYTHONPATH = Join-Path $env:TEMP 'smart-parking-phase5-deps'
.\.venv\Scripts\python.exe ..\simulator\park_sim.py --env-file .env.mqtt --initial EMPTY
```

```powershell
Set-Location 'C:\Users\lenovo\Desktop\IOT_project\smart-parking\backend'
$env:PYTHONPATH = Join-Path $env:TEMP 'smart-parking-phase5-deps'
.\.venv\Scripts\python.exe ..\simulator\gate_sim.py --env-file .env.mqtt
```

**Terminal 5 — run the dashboard**

```powershell
Set-Location 'C:\Users\lenovo\Desktop\IOT_project\smart-parking\frontend'
npm.cmd ci
npm.cmd run dev
```

Open [http://127.0.0.1:5173](http://127.0.0.1:5173) and paste the private
`PARKING_DEV_ADMIN_TOKEN`, `PARKING_DEV_OPERATOR_TOKEN`, or
`PARKING_DEV_VIEWER_TOKEN` already in the isolated backend profile. The
MQTT passwords and camera credentials stay on the controllers and backend.
For entry and exit, follow the [Phase 4 simulator steps](#manual-camera-and-gate-cycle)
and watch the dashboard update. If using an older demo profile, set
`PARKING_DASHBOARD_DEVICE_MODE=simulated` inside that development profile.
Without declared provenance the devices screen labels the mode unverified.

### Live updates and environment

Vite proxies `/api` (REST and WebSocket) to `http://127.0.0.1:8000`.
Set `VITE_DEV_PROXY_TARGET` for a different local backend. The browser defaults
to same-origin requests. To point it directly at a separate backend, set
`VITE_API_BASE_URL` in the frontend environment before building and allow
that exact frontend URL in the backend's comma-separated
`PARKING_FRONTEND_ORIGINS`. A deployed same-origin proxy must forward WebSocket
upgrades on `/api` and serve the SPA entry point for frontend routes.

`/api/v1/dashboard/live` receives the same access token in its first message,
not in the URL. It sends only ready and refresh notifications. The dashboard
then reads the authorized REST data. It retries dropped connections with
backoff, refreshes on reconnection, and polls every five seconds while live
transport is unavailable. Failed refreshes label previously received data
stale. The backend checks the snapshot once a second per connection, a cadence
intended for this small dashboard. The browser does not connect to Mosquitto.

### Build and test

From `frontend`:

```powershell
npm.cmd run typecheck
npm.cmd run test
npm.cmd run build
```

From `backend` with the dashboard Python dependencies on `PYTHONPATH`:

```powershell
$env:PARKING_MQTT_LIVE_TEST = '1'
.\.venv\Scripts\python.exe -m pytest -q
```

### Monitoring limits

- The map shows logical availability separately from the sensor reading. A
  reserved, physically empty space is still reserved. Distance is shown only
  when the backend reports it. Current telemetry provides state and time.
- Gate positions are commanded, and acknowledgements do not establish physical
  position, passage, or crossing clearance. The dashboard displays evidence
  without operating the gates.
- The last camera capture is displayed as an observation. Camera connectivity
  remains unknown without a heartbeat.
- Activity is derived from actual capture, linked recognition, session, gate
  and latest sensor records. The dashboard does not reconstruct missing
  sensor or device history.

The browser acceptance run used Microsoft Edge, a temporary SQLite database,
native Mosquitto, both Python controller simulators and REAL ANPR. It observed
the entrance and exit flow, the recovered space, the backend's completed-session
fee and the gate controller changing to offline. The Phase 5 backend suite
passed 239 tests, including the two earlier native MQTT scenarios. The frontend
suite passed eight tests, and TypeScript and the production build passed.

## Phase 6 validation

- [Validation report](../docs/PHASE6_VALIDATION.md)
- [Windows demo and startup commands](../docs/DEMO_WINDOWS.md)
- [Firmware and Wokwi procedure](../docs/WOKWI_VALIDATION.md)
- [Hardware readiness and camera passage plan](../docs/HARDWARE_READINESS.md)
