# Day 14 Lab - Mission Answers

> **Sinh viên:** Pham Minh Tam · **MSSV:** 2A202604097 · **Lớp:** K5-L3B

---

## Part 1: Localhost vs Production

### Exercise 1.1: Anti-patterns tìm được trong `01-localhost-vs-production/develop/app.py`

| # | Anti-pattern | Dòng code | Vì sao nguy hiểm |
|---|---|---|---|
| 1 | **Hardcode secret**: API key và mật khẩu DB nằm thẳng trong code | L17 `OPENAI_API_KEY = "sk-hardcoded-..."`, L18 `DATABASE_URL = "postgresql://admin:password123@..."` | Push lên GitHub là lộ key ngay. Bot quét repo public sẽ lấy được trong vài phút, và key nằm lại trong lịch sử commit dù sau này có xoá file |
| 2 | **Log ra secret** | L34 `print(f"[DEBUG] Using key: {OPENAI_API_KEY}")` | Key bị ghi vào log, và ai đọc được log (log aggregator, người vận hành) cũng thấy key. Lúc chạy thử, stdout in đúng `Using key: sk-hardcoded-fake-key-never-do-this` |
| 3 | **Config cứng, không đọc từ env** | L21 `DEBUG = True`, L22 `MAX_TOKENS = 500` | Muốn đổi giữa dev, staging và prod thì phải sửa code rồi build lại. Vi phạm 12-Factor (III. Config) |
| 4 | **Dùng `print()` thay cho logging** | L33, L34, L38 | Không có level, không có timestamp, không có cấu trúc JSON. Log aggregator (Loki, Datadog) không parse hay lọc được, và không tắt được log DEBUG khi lên production |
| 5 | **Không có health check** | Không có `/health`, `/ready` (comment L42–43). Chạy thử `GET /health` trả **404** | Platform (Railway, Render, K8s) không biết agent còn sống hay đã treo để restart. Load balancer cũng không biết khi nào nên đưa traffic vào |
| 6 | **Bind `localhost`** | L51 `host="localhost"` | Chỉ nhận kết nối từ chính máy đó. Chạy trong container thì bên ngoài container không gọi vào được, phải dùng `0.0.0.0` |
| 7 | **Port cố định** | L52 `port=8000` | Railway và Render inject port qua biến `PORT`. Port cứng thì platform route traffic tới sai cổng |
| 8 | **Bật `reload=True` trong production** | L53 | Tốn CPU vì phải theo dõi file, sinh thêm tiến trình reloader, và có thể tự khởi động lại giữa chừng. Chỉ nên dùng khi dev |
| 9 | **Không xử lý tắt an toàn (graceful shutdown)** | Không có handler SIGTERM hay lifespan | Khi platform tắt hoặc redeploy container, các request đang chạy bị cắt ngang và kết nối không được đóng gọn |
| 10 | **Không validate input** | L31 `def ask_agent(question: str)` | Chuỗi rỗng hay quá dài vẫn đi thẳng vào LLM, tốn tiền vô ích |

### Exercise 1.2: Chạy bản develop

```text
$ curl -i -X POST "http://localhost:8000/ask?question=Hello"
HTTP/1.1 200 OK
content-type: application/json

{"answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận."}

$ curl -i -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"question":"Hello"}'
HTTP/1.1 422 Unprocessable Content
{"detail":[{"type":"missing","loc":["query","question"],"msg":"Field required","input":null}]}

$ curl -o /dev/null -w '%{http_code}' http://localhost:8000/health
404
```

Stdout của server (đây là bằng chứng secret bị lộ ra log):

```text
INFO:     Uvicorn running on http://localhost:8000 (Press CTRL+C to quit)
INFO:     Started reloader process [17300] using WatchFiles
[DEBUG] Got question: Hello
[DEBUG] Using key: sk-hardcoded-fake-key-never-do-this
[DEBUG] Response: Tôi là AI agent được deploy lên cloud. ...
```

**Nhận xét:** app chạy được, nhưng **chưa sẵn sàng cho production**. Nó chỉ listen trên `localhost`, chạy reloader, in key ra log và không có `/health`.

### Exercise 1.3: So sánh develop và production

Chạy bản production (cấu hình qua biến môi trường, không commit `.env`):

```text
$ curl -i -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"question":"Hello"}'
HTTP/1.1 200 OK
{"question":"Hello","answer":"Đây là câu trả lời từ AI agent (mock). ...","model":"gpt-4o-mini"}

$ curl -i http://localhost:8000/health
HTTP/1.1 200 OK
{"status":"ok","uptime_seconds":3.8,"version":"1.0.0","environment":"development","timestamp":"2026-11-26T07:16:08.791598+00:00"}

$ curl -i http://localhost:8000/ready
HTTP/1.1 200 OK
{"ready":true}
```

Log khởi động: `Uvicorn running on http://0.0.0.0:8000` và `WARNING: OPENAI_API_KEY not set — using mock LLM`. Bản này không in key ra log.

| Feature | Develop | Production | Tại sao quan trọng? |
|---|---|---|---|
| **Config** | Hardcode trong code (`DEBUG = True`, `MAX_TOKENS = 500`, key, DB URL) | Đọc từ env var qua `config.py` (`os.getenv(...)`), có `validate()` dừng ngay khi thiếu `AGENT_API_KEY` ở production | Cùng một image chạy được ở mọi môi trường, chỉ đổi env. Secret không nằm trong code hay git. Sai config thì phát hiện ngay lúc khởi động, không phải lúc đang phục vụ |
| **Secrets** | Key nằm trong code và bị in ra log | Lấy từ env, log chỉ ghi `question_length`, không ghi key | Tránh lộ key qua git và qua log |
| **Health check** | Không có (`/health` trả 404) | `/health` (liveness: uptime, version) và `/ready` (readiness: trả 503 khi chưa sẵn sàng hoặc đang tắt) | Platform dựa vào `/health` để restart container chết. Load balancer dựa vào `/ready` để chỉ gửi traffic tới instance đã sẵn sàng |
| **Logging** | `print()` | Structured JSON qua `logging` (`{"time":..,"level":..,"msg":..}`), level tuỳ `DEBUG` | Log aggregator parse, lọc và alert được. Tắt được DEBUG ở production |
| **Shutdown** | Đột ngột, không có handler | Graceful: `lifespan` đặt `is_ready = False`, chờ request đang chạy xong, đóng tài nguyên; có handler `SIGTERM` | Lúc redeploy hay scale down không làm rớt request đang xử lý của người dùng |
| **Host binding** | `localhost` | `0.0.0.0` (từ `HOST`) | Chạy được trong container, nhận được traffic từ bên ngoài |
| **Port** | Cứng `8000` | Đọc từ `PORT` | Railway và Render inject `PORT`, port cứng sẽ không chạy |
| **Reload** | Luôn `reload=True` | `reload=settings.debug` (chỉ bật khi dev) | Production không tốn tài nguyên cho file watcher, cũng không bị tự restart |
| **Input** | Query param, không kiểm tra | JSON body, thiếu `question` thì trả 422 với thông báo rõ | Báo lỗi rõ ràng, không đẩy input rác vào LLM |
| **CORS** | Không cấu hình | Chỉ cho các origin trong `ALLOWED_ORIGINS` | Hạn chế website lạ gọi API từ trình duyệt |

### Checkpoint 1: Tự kiểm tra

- **Vì sao hardcode secret nguy hiểm:** code đi qua git, CI, image, máy đồng nghiệp, nên secret đi theo tới mọi nơi đó và nằm vĩnh viễn trong lịch sử commit. Một khi đã lộ thì phải revoke key, xoá file thôi là không đủ.
- **Cách dùng env var:** `os.getenv("PORT", "8000")` kèm default an toàn; secret thì không có default. Local đặt qua `.env` (đã có trong `.gitignore`), cloud đặt trong dashboard của platform.
- **Vai trò của health check:** liveness (`/health`) trả lời câu hỏi "tiến trình còn sống không, có cần restart không". Readiness (`/ready`) trả lời câu hỏi "có nên gửi traffic vào chưa".
- **Graceful shutdown:** khi nhận SIGTERM thì ngừng nhận request mới (`/ready` chuyển sang 503), xử lý nốt các request đang chạy, đóng kết nối rồi mới thoát.
- **Một anti-pattern cụ thể đã được sửa:** `develop/app.py` L51–52 `host="localhost", port=8000` được sửa ở `production/app.py` L196–197 thành `host=settings.host, port=settings.port`. Hai giá trị này lấy từ `config.py` L17–18 `os.getenv("HOST", "0.0.0.0")` và `int(os.getenv("PORT", "8000"))`.

---

## Part 2: Docker

### Exercise 2.1: Câu hỏi về `02-docker/develop/Dockerfile`

1. **Base image:** `python:3.11` (L8). Đây là bản Debian đầy đủ, có sẵn gcc, git, header và nhiều công cụ build, nên rất nặng. Bên trong container đo được `Python 3.11.18`.
2. **Working directory:** `/app` (L11, `WORKDIR /app`). Mọi lệnh `COPY` hay `RUN` sau đó đều chạy tương đối với `/app`. Chạy `docker exec ... pwd` trả về `/app`.
3. **Vì sao `COPY requirements.txt` đứng trước `COPY app.py`:** Docker cache theo từng layer. Một layer chỉ phải build lại khi input của nó thay đổi, và khi đó mọi layer phía sau cũng bị build lại. `requirements.txt` hiếm khi đổi, còn code thì đổi liên tục. Đặt `COPY requirements.txt` và `RUN pip install` lên trước thì mỗi lần sửa `app.py` chỉ phải build lại layer `COPY app.py`, còn layer `pip install` (chậm nhất) vẫn lấy từ cache. Nếu `COPY . .` đứng trước thì sửa một dòng code cũng phải cài lại toàn bộ dependencies. Lưu ý: `pip install --no-cache-dir` chỉ tắt cache tải package của pip để image nhỏ hơn, không tắt Docker layer cache.
4. **CMD và ENTRYPOINT khác nhau thế nào:**
   - `CMD ["python", "app.py"]` là lệnh **mặc định**, bị ghi đè hoàn toàn khi truyền lệnh khác lúc chạy. Ví dụ `docker run my-agent:develop sh` sẽ chạy `sh` thay cho app.
   - `ENTRYPOINT` là phần **cố định** của container, tham số truyền khi `docker run` được nối thêm vào sau nó, và chỉ đổi được bằng cờ `--entrypoint`.
   - Hai cái thường đi chung: `ENTRYPOINT ["uvicorn"]` cộng `CMD ["main:app", "--port", "8000"]`, trong đó CMD đóng vai trò tham số mặc định cho ENTRYPOINT.
   - Cả hai nên viết ở dạng exec (mảng JSON) để tiến trình là PID 1 và nhận được SIGTERM trực tiếp, cần cho graceful shutdown. Dạng shell (`CMD python app.py`) sẽ bọc tiến trình trong `/bin/sh -c`, và sh không chuyển tiếp signal.

### Exercise 2.2: Build và chạy bản develop

```text
$ docker build -f 02-docker/develop/Dockerfile -t my-agent:develop .
$ docker run -d --name k5-dev -p 8000:8000 my-agent:develop
$ curl -i -X POST "http://localhost:8000/ask?question=What%20is%20Docker%3F"
HTTP/1.1 200 OK
{"answer":"Container là cách đóng gói app để chạy ở mọi nơi. Build once, run anywhere!"}

$ curl -i http://localhost:8000/health
HTTP/1.1 200 OK
{"status":"ok","uptime_seconds":3.9,"container":true}

$ docker ps
k5-dev  my-agent:develop  Up 4 seconds  0.0.0.0:8000->8000/tcp

$ docker logs k5-dev
INFO:     Uvicorn running on http://0.0.0.0:8000 (Press CTRL+C to quit)
INFO:     172.17.0.1:33994 - "POST /ask?question=What%20is%20Docker%3F HTTP/1.1" 200 OK
INFO:     172.17.0.1:34000 - "GET /health HTTP/1.1" 200 OK

$ docker exec k5-dev sh -c "whoami; pwd; ls /app"
root            <- bản develop chạy bằng root
/app
__pycache__  app.py  requirements.txt  utils
```

(App bản develop nhận `question` qua query, xem mục *Lưu ý khi làm bài* số 3. Request đi từ `172.17.0.1`, là gateway của mạng bridge mặc định của Docker.)

### Exercise 2.3: Multi-stage build (`02-docker/production/Dockerfile`)

- **Stage 1 (`builder`, L16–29):** dùng `python:3.11-slim`, cài thêm `gcc` và `libpq-dev`, rồi `pip install --user -r requirements.txt` vào `/root/.local`. Stage này chỉ dùng để build và **không được ship** đi.
- **Stage 2 (`runtime`, L36–72):** bắt đầu lại từ một `python:3.11-slim` sạch, tạo user không phải root `appuser`, rồi chỉ `COPY --from=builder /root/.local` (các package đã cài, **37,8 MB** theo `docker history`) cùng `main.py` và `utils/mock_llm.py`. Stage này `chown`, chuyển sang `USER appuser`, khai báo `HEALTHCHECK`, rồi chạy `uvicorn ... --workers 2`.
- **Vì sao image nhỏ hơn:**
  1. Base là `slim` (khoảng 120 MB) thay vì bản đầy đủ (khoảng 1 GB).
  2. gcc, libpq-dev, cache apt và pip chỉ nằm ở stage builder và bị bỏ lại. Image cuối chỉ chứa các layer của stage runtime.
  3. Chỉ copy đúng những file cần chạy, không `COPY . .`.

  Ngoài nhỏ hơn, image còn an toàn hơn: chạy bằng `appuser` thay cho root, và không có compiler để kẻ tấn công lợi dụng. Kiểm tra bằng `docker exec`: `whoami` ra `appuser`, `which gcc` ra `no gcc`. Container lên trạng thái `(healthy)` nhờ `HEALTHCHECK`.

Kích thước đo được trên máy (`docker images` và `docker image inspect --format '{{.Size}}'`):

```text
$ docker build -f 02-docker/production/Dockerfile -t my-agent:advanced .
$ docker images my-agent
my-agent:advanced   163MB    (162 882 434 bytes)
my-agent:develop    1.15GB   (1 154 311 927 bytes)
```

| Image | Base | Kích thước |
|---|---|---:|
| `my-agent:develop` | `python:3.11`, single-stage | **1154,3 MB** |
| `my-agent:advanced` | `python:3.11-slim`, multi-stage | **162,9 MB** |
| **Chênh lệch** | | **nhỏ hơn 991,4 MB, tức giảm 85,9% (nhỏ hơn khoảng 7,1 lần)** |

Công thức: `(1154,3 − 162,9) / 1154,3 = 85,9%`.

Test container production (JSON body):

```text
$ docker run -d --name k5-adv -p 8000:8000 my-agent:advanced
$ curl -i -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"question":"What is Docker?"}'
HTTP/1.1 200 OK
{"answer":"Container là cách đóng gói app để chạy ở mọi nơi. Build once, run anywhere!"}

$ docker logs k5-adv
{"time":"2026-11-26 07:24:20,497","level":"INFO","msg":"Starting agent..."}
{"time":"2026-11-26 07:24:20,590","level":"INFO","msg":"Agent ready"}
{"time":"2026-11-26 07:24:25,141","level":"INFO","msg":"{"event": "request", "q_len": 15}"}
```

> **Ghi chú debug:** lần đầu gọi bằng `curl.exe` trong PowerShell 5.1, chuỗi JSON có dấu cách bị cắt đôi khi truyền tham số, nên app trả **500**. `docker logs` cho thấy lỗi `json.decoder.JSONDecodeError: Unterminated string`. Ghi body ra file rồi gửi bằng `--data-binary @file` thì được 200. Bài học rút ra cho Part 6: app này để lọt **500 kèm stack trace** khi nhận JSON hỏng. Ở Part 6 cần bắt lỗi này và trả mã 4xx rõ ràng (tiêu chí "Xử lý lỗi").

### Exercise 2.4: Docker Compose stack

Chạy (đặt `-p` riêng để không trùng tên project với các thư mục `production/` khác; trước đó tạo file rỗng `.env.local`, file này đã nằm trong `.gitignore`):

```bash
touch 02-docker/production/.env.local
docker compose -p k5-day14-docker -f 02-docker/production/docker-compose.yml up -d --build
```

**Các service được bật:**

```text
$ docker compose -p k5-day14-docker -f 02-docker/production/docker-compose.yml ps
SERVICE   IMAGE                   STATUS                    PORTS
agent     k5-day14-docker-agent   Up 13 seconds (healthy)   8000/tcp
nginx     nginx:alpine            Up 13 seconds             0.0.0.0:80->80/tcp, 0.0.0.0:443->443/tcp
qdrant    qdrant/qdrant:v1.9.0    Up 24 seconds (healthy)   6333-6334/tcp
redis     redis:7-alpine          Up 24 seconds (healthy)   6379/tcp
```

**Sơ đồ kiến trúc:**

```text
                   Client (curl / browser)
                            │  HTTP :80  (cổng DUY NHẤT mở ra host)
                            ▼
   ┌──────────────────────── network "internal" (bridge) ────────────────────────┐
   │                                                                             │
   │   ┌─────────────────────────────┐                                           │
   │   │ nginx  (nginx:alpine)       │  reverse proxy + load balancer            │
   │   │ - rate limit 10 r/s/IP      │  upstream agent_backend → agent:8000      │
   │   │   burst 20 → 429            │                                           │
   │   │ - security headers          │                                           │
   │   └──────────────┬──────────────┘                                           │
   │                  │ proxy_pass http://agent:8000  (DNS nội bộ theo tên service)│
   │                  ▼                                                          │
   │   ┌─────────────────────────────┐                                           │
   │   │ agent  (FastAPI, uvicorn x2)│  build multi-stage, target: runtime       │
   │   │ healthcheck GET /health     │  env: REDIS_URL, QDRANT_URL, .env.local   │
   │   └───────┬─────────────┬───────┘                                           │
   │           │             │   depends_on: condition: service_healthy          │
   │           ▼             ▼                                                   │
   │   ┌──────────────┐ ┌──────────────────┐                                     │
   │   │ redis :6379  │ │ qdrant :6333     │                                     │
   │   │ cache/session│ │ vector DB (RAG)  │                                     │
   │   │ vol redis_data│ │ vol qdrant_data │                                     │
   │   └──────────────┘ └──────────────────┘                                     │
   └─────────────────────────────────────────────────────────────────────────────┘
```

**Các service giao tiếp với nhau thế nào:**
- Bốn service nằm chung network bridge `internal` (`k5-day14-docker_internal`) và gọi nhau **bằng tên service** qua DNS nội bộ của Docker: `agent:8000`, `redis://redis:6379/0`, `http://qdrant:6333`.
- Chỉ **nginx** publish cổng ra host (80 và 443). `agent`, `redis`, `qdrant` không publish cổng nào. Kiểm tra: gọi thẳng `curl http://localhost:8000/health` ra `000`, tức không kết nối được, nên mọi traffic bắt buộc phải đi qua Nginx.
- Thứ tự khởi động do `depends_on` + `condition: service_healthy` quyết định: redis và qdrant phải healthy trước, sau đó mới tới agent, rồi tới nginx. Log `up` cũng cho thấy đúng thứ tự `redis Healthy`, `qdrant Healthy`, `agent Started`, `nginx Started`.
- Dữ liệu redis và qdrant nằm trong named volume (`redis_data`, `qdrant_data`), nên không mất khi container bị tạo lại.
- Ghi chú: bản `main.py` mẫu chưa thực sự gọi Redis hay Qdrant. Biến môi trường đã được truyền vào, còn việc dùng chúng thuộc về Part 5 và Part 6.

**Test qua Nginx:**

```text
$ curl -i http://localhost/health
HTTP/1.1 200 OK
Server: nginx
X-Frame-Options: DENY
X-Content-Type-Options: nosniff
X-XSS-Protection: 1; mode=block
{"status":"ok","uptime_seconds":11.6,"version":"2.0.0","timestamp":"2026-11-26T07:25:16.677157"}

$ curl -i -X POST http://localhost/ask -H "Content-Type: application/json" -d '{"question":"Explain microservices"}'
HTTP/1.1 200 OK
Server: nginx
{"answer":"Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé."}

$ curl -o /dev/null -w '%{http_code}' http://localhost:8000/health    # gọi thẳng agent, bỏ qua nginx
000

$ for i in $(seq 40); do curl -s -o /dev/null -w '%{http_code}\n' http://localhost/; done | sort | uniq -c
     30 200
     10 429      <- rate limit của Nginx (10 r/s, burst 20) chặn bớt, agent không nhận các request này
```

Header `Server: nginx` cùng các security header (`X-Frame-Options`...) cho thấy response đã đi qua Nginx. Dọn stack: `docker compose -p k5-day14-docker -f 02-docker/production/docker-compose.yml down`.

### Checkpoint 2: Tự kiểm tra

- **Cấu trúc Dockerfile:** `FROM` (base) → `WORKDIR` → `COPY` file dependency → `RUN` cài đặt → `COPY` code → `USER` → `EXPOSE` → `HEALTHCHECK` → `CMD`. Mỗi lệnh tạo ra một layer, và thứ tự các lệnh quyết định cache có dùng được hay không.
- **Lợi ích của multi-stage:** tách môi trường build khỏi môi trường chạy. Image ở đây giảm 85,9% (từ 1154,3 MB còn 162,9 MB), không còn compiler, chạy bằng user không phải root, nên bề mặt tấn công nhỏ hơn và pull hay deploy cũng nhanh hơn.
- **Docker Compose:** khai báo nhiều service cùng network, volume, healthcheck và thứ tự phụ thuộc trong một file. Một lệnh `up` dựng được cả stack giống hệt nhau trên mọi máy.
- **Debug container:** `docker logs <name>` để xem stdout và stderr (chính lệnh này đã tìm ra lỗi `JSONDecodeError` ở trên). `docker exec -it <name> sh` để vào bên trong kiểm tra user, file, biến môi trường. `docker ps` để xem trạng thái `(healthy)`. Với Compose thì dùng `docker compose -p <project> logs <service>`.

---

## Part 3: Cloud Deployment

> Theo lộ trình K5, Part 3 làm ở CP6 (sau Part 6) và deploy **chính agent Part 6** (`06-lab-complete/`). Chi tiết lệnh, biến môi trường và kết quả test nằm trong [`DEPLOYMENT.md`](DEPLOYMENT.md).

### Exercise 3.1: Railway deployment (nền tảng chính)

- **URL:** https://agent-production-6a3d6163.up.railway.app
- **Project:** `k5-day14-agent`, gồm service `agent` (build từ `06-lab-complete/Dockerfile` theo `railway.toml`) và service `Redis` (Railway database). `REDIS_URL=${{Redis.REDIS_URL}}` trỏ vào mạng nội bộ `redis.railway.internal:6379`.
- **Secret:** `AGENT_API_KEY` sinh ngẫu nhiên và chỉ đặt bằng biến môi trường trên Railway, không có trong code hay repo.
- **Screenshot:** `screenshots/dashboard.png`, `screenshots/running.png`, `screenshots/test.png`

4 lệnh tự kiểm của CP6:

```text
$ curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/health"
200
$ curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/ready"
200
$ curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -d '{"question":"Hello"}'
401
$ curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -H "X-API-Key: $AGENT_API_KEY" -d '{"question":"Hello"}'
200
```

Thêm vào đó: `/ready` trả `{"ready":true,"redis":"ok"}`, rate limit trên cloud cho kết quả `200 ×8` rồi `429 ×3`, và `check_production_ready.py --public-url <URL>` báo **PASS 12/12 · 44/44 checks** (gồm `Public URL: GET /health → 200`).

**Gặp phải trong lúc deploy:** CLI Railway 5.75 cảnh báo *"Config as Code (railway.toml) is deprecated... Existing files keep working until 2026-12-01"*. Vì `railway.toml` vẫn hoạt động tới sau hạn nộp bài, và script chấm yêu cầu `railway.toml`, mình giữ file này. Về lâu dài nên chuyển sang `.railway/railway.ts` bằng `railway config migrate`.

### Nền tảng còn lại: so sánh `railway.toml` và `render.yaml`

Cả hai file đều nằm trong `06-lab-complete/`, đều cấu hình đúng và đều qua script chấm. Mình deploy thật lên Railway; `render.yaml` được viết sẵn để có thể deploy Render dưới dạng Blueprint.

| Khía cạnh | `railway.toml` | `render.yaml` | Vì sao khác |
|---|---|---|---|
| **Phạm vi** | Chỉ cấu hình **một service** (build và deploy agent) | Mô tả **cả hạ tầng** (Blueprint): service `web` cộng service `keyvalue` (Redis) | Railway tạo Redis bằng lệnh hoặc dashboard (`railway add --database redis`), còn file toml chỉ điều khiển cách build/deploy. Render theo kiểu Infrastructure-as-Code: một file khai báo mọi tài nguyên |
| **Build** | `[build] builder = "DOCKERFILE"`, `dockerfilePath` | `runtime: docker`, `dockerfilePath`, `dockerContext`, `rootDir: 06-lab-complete` | Render đọc Blueprint ở **gốc repo GitHub**, nên phải chỉ `rootDir` tới thư mục con. Railway CLI upload thẳng thư mục hiện tại (`cd 06-lab-complete && railway up`), nên không cần |
| **Health check** | `[deploy] healthcheckPath = "/health"`, `healthcheckTimeout = 100` | `healthCheckPath: /health` | Cùng ý tưởng: platform chỉ chuyển traffic sang bản deploy mới khi `/health` trả 200 (deploy không downtime) |
| **Restart** | `restartPolicyType = "ON_FAILURE"`, `restartPolicyMaxRetries = 3` | Không khai báo (Render tự restart) | Railway cho chỉnh chính sách restart, còn Render dùng mặc định |
| **Biến môi trường và secret** | **Không có** trong file. Đặt bằng `railway variables` hoặc dashboard; `REDIS_URL=${{Redis.REDIS_URL}}` là tham chiếu sang service khác | Có trong `envVars`. Biến thường ghi `value`; secret dùng **`generateValue: true`** (Render tự sinh) hoặc `sync: false` (nhập tay trên dashboard); `REDIS_URL` dùng `fromService: {type: keyvalue, property: connectionString}` | File `render.yaml` được commit lên Git, nên **không được** ghi giá trị secret. Render giải quyết bằng `generateValue`/`sync: false`. Railway tách hẳn biến ra khỏi file |
| **Port** | Không khai báo; Railway cấp `PORT`, Dockerfile đọc `${PORT:-8000}` | Không khai báo; Render cũng cấp `PORT` | Cả hai platform đều inject `PORT`, nên CMD phải đọc biến, không được cứng cổng |
| **Gói và region** | Không có trong file (chọn ở dashboard) | `plan: free`, `region: singapore` | Render cho khai báo cả gói và vị trí trong Blueprint |
| **Cách deploy** | `railway up` từ máy (CLI upload code) hoặc nối GitHub | Push lên GitHub, rồi Dashboard → New → Blueprint, chọn repo | Railway hợp làm nhanh từ máy local; Render đi theo luồng GitOps |

**Kết luận:** Railway nhanh hơn cho lab, vì một lệnh CLI là có URL và Redis thêm bằng một lệnh nữa. Render mạnh hơn ở chỗ **toàn bộ hạ tầng nằm trong một file được version control**, nên tái tạo được y hệt; đổi lại phải cẩn thận để không ghi secret vào file đó.

### Exercise 3.3: GCP Cloud Run, pipeline CI/CD (đọc `cloudbuild.yaml` và `service.yaml`)

1. **Trigger:** mỗi lần push lên `main`, Cloud Build chạy `cloudbuild.yaml` với 4 bước tuần tự (nối với nhau bằng `waitFor`).
2. **`test`:** trong container `python:3.11-slim`, chạy `pip install` rồi `pytest tests/`. Test fail thì pipeline **dừng**, không build.
3. **`build` rồi `push`:** build Docker image gắn 2 tag, `:$COMMIT_SHA` (bất biến, dùng để rollback) và `:latest` (dùng làm `--cache-from` để tăng tốc), rồi push lên Container Registry `gcr.io/$PROJECT_ID/ai-agent`.
4. **`deploy`:** `gcloud run deploy` lên `asia-southeast1` bằng **đúng image `:$COMMIT_SHA`**, giới hạn 1 vCPU / 512 MiB, `min-instances=1` (tránh cold start), `max-instances=10`, timeout 60 giây. `ENVIRONMENT=production` đặt qua `--set-env-vars`, còn `OPENAI_API_KEY` lấy từ **Secret Manager** (`--set-secrets`), không hardcode.
5. **`service.yaml`** mô tả cùng service đó theo kiểu IaC (Knative): autoscale 1–10 instance, mỗi instance nhận tối đa 80 request đồng thời (`containerConcurrency: 80`), secret `AGENT_API_KEY` và `OPENAI_API_KEY` lấy qua `secretKeyRef`, `livenessProbe` gọi `/health` mỗi 30 giây, `startupProbe` gọi `/ready` (Cloud Run chỉ đưa traffic vào sau khi `/ready` trả 200). Áp dụng bằng `gcloud run services replace service.yaml`.

---

## Part 4: API Security

### Exercise 4.1: API Key authentication (`04-api-gateway/develop/app.py`)

**API key được kiểm tra ở đâu?**
- Hàm dependency `verify_api_key()` (L39–54) đọc header `X-API-Key` thông qua `APIKeyHeader(name="X-API-Key", auto_error=False)` (L36).
- Endpoint `/ask` gắn dependency đó bằng `_key: str = Depends(verify_api_key)` (L70), nên FastAPI chạy hàm kiểm tra **trước khi** vào thân endpoint.
- Muốn bảo vệ endpoint nào thì chỉ cần thêm `Depends(verify_api_key)` vào endpoint đó. `/` và `/health` để public, vì platform cần gọi health check mà không có key.

**Điều gì xảy ra nếu sai key?**
- Thiếu header thì trả **401** `"Missing API key..."` (L44–48).
- Có header nhưng sai giá trị thì trả **403** `"Invalid API key."` (L49–53).
- Trong cả hai trường hợp, request bị chặn trước khi gọi LLM, nên không tốn tiền.

> ⚠️ Khác với yêu cầu ở Part 6: script chấm `06-lab-complete` yêu cầu **thiếu hoặc sai key đều phải là 401**. Bản mẫu này trả 403 khi sai key, nên ở Part 6 phải trả 401 cho cả hai trường hợp.

**Làm sao xoay vòng (rotate) key?**
- Key đọc từ biến môi trường `AGENT_API_KEY` (L35), không nằm trong code. Để rotate, chỉ cần đổi biến môi trường trên platform rồi restart hoặc redeploy, không phải sửa code.
- Để rotate **không gây downtime**, nên cho phép hai key cùng lúc trong một khoảng chuyển tiếp, ví dụ `AGENT_API_KEYS=new,old` và kiểm tra `api_key in keys`. Báo client chuyển sang key mới, rồi xoá key cũ.
- Đã lộ key thì phải revoke ngay.
- Thêm vài điểm nên cải thiện: dùng `hmac.compare_digest()` để so sánh key, tránh tấn công dò theo thời gian (timing attack); bỏ default `"demo-key-change-in-production"` (L35) để app dừng hẳn khi thiếu key; và [L91](04-api-gateway/develop/app.py#L91) đang `print` key ra console, đây là anti-pattern đã nêu ở Part 1.

**Kết quả test** (chạy `AGENT_API_KEY=secret-key-123`):

```text
$ curl -i -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 401 Unauthorized
{"detail":"Missing API key. Include header: X-API-Key: <your-key>"}

$ curl -i -X POST http://localhost:8000/ask -H "X-API-Key: wrong-key" -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 403 Forbidden
{"detail":"Invalid API key."}

$ curl -i -X POST http://localhost:8000/ask -H "X-API-Key: ***" -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 200 OK
{"question":"Hello","answer":"Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé."}

$ curl -o /dev/null -w '%{http_code}' http://localhost:8000/health      # public
200
```

### Exercise 4.2: JWT authentication (`04-api-gateway/production/auth.py`)

**Luồng xác thực JWT:**

```text
1. Client  ── POST /auth/token {"username","password"} ──►  Server
           authenticate_user(): so với DEMO_USERS, sai thì trả 401 "Invalid credentials"
           create_token(): payload {sub, role, iat, exp = now + 60'}
                           ký HMAC-SHA256 bằng JWT_SECRET (đọc từ env)
2. Client  ◄── {"access_token": "eyJ...", "expires_in_minutes": 60} ──
3. Client  ── POST /ask, header "Authorization: Bearer eyJ..." ──►  Server
           verify_token(): jwt.decode() kiểm tra chữ ký và exp
             - không có header        → 401 (+ WWW-Authenticate: Bearer)
             - token hết hạn          → 401 "Token expired"
             - chữ ký sai hoặc rác    → 403 "Invalid token"
             - hợp lệ → trả {username, role} cho endpoint, KHÔNG cần tra DB
4. Endpoint dùng role để chọn rate limiter (user / admin) và cost guard
```

- **Stateless:** server không cần lưu session. Mọi thông tin cần thiết (`sub`, `role`, `exp`) nằm sẵn trong token và được bảo vệ bằng chữ ký, nên instance nào cũng tự kiểm tra được. Điều này hợp với việc scale ngang.
- **Lưu ý:** payload chỉ được **mã hoá base64, không bị mã hoá bí mật**. Ai cầm token cũng đọc được nội dung (thử bên dưới), nên không bao giờ đặt mật khẩu hay dữ liệu nhạy cảm vào payload. Chữ ký chỉ đảm bảo **không ai sửa được** nội dung nếu không có `JWT_SECRET`.
- **Đánh đổi so với API key:** token có hạn dùng (60 phút) và mang theo role. Nhược điểm là khó thu hồi một token trước khi nó hết hạn, trừ khi có thêm danh sách token bị cấm (denylist) trong Redis.

**Kết quả test** (tài khoản `student` / `demo123`, endpoint `POST /auth/token`; token đã được che):

```text
$ curl -i -X POST http://localhost:8000/auth/token -H "Content-Type: application/json" -d '{"username":"student","password":"wrong"}'
HTTP/1.1 401 Unauthorized
{"detail":"Invalid credentials"}

$ curl -X POST http://localhost:8000/auth/token -H "Content-Type: application/json" -d '{"username":"student","password":"demo123"}'
{"access_token":"eyJ***MASKED***","token_type":"bearer","expires_in_minutes":60,"hint":"Include in header: Authorization: Bearer eyJ***MASKED***"}

# Decode phần payload bằng base64 (không cần secret), cho thấy JWT không giấu nội dung:
{'sub': 'student', 'role': 'user', 'iat': 1795678554, 'exp': 1795682154}      # exp - iat = 3600s = 60 phút

$ curl -i -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"question":"Explain JWT"}'
HTTP/1.1 401 Unauthorized
www-authenticate: Bearer
{"detail":"Authentication required. Include: Authorization: Bearer <token>"}

$ curl -i -X POST http://localhost:8000/ask -H "Authorization: Bearer abc.def.ghi" -H "Content-Type: application/json" -d '{"question":"Explain JWT"}'
HTTP/1.1 403 Forbidden
{"detail":"Invalid token."}

$ TOKEN="eyJ***MASKED***"
$ curl -i -X POST http://localhost:8000/ask -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"question":"Explain JWT"}'
HTTP/1.1 200 OK
x-content-type-options: nosniff
x-frame-options: DENY
{"question":"Explain JWT","answer":"Agent đang hoạt động tốt! ...","usage":{"requests_remaining":9,"budget_remaining_usd":1.6e-05}}

$ curl -i -X POST http://localhost:8000/ask -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"question":""}'
HTTP/1.1 422 Unprocessable Content          # Pydantic: question min_length=1, max_length=1000
```

> **Bug trong code mẫu:** `budget_remaining_usd` ([app.py:160](04-api-gateway/production/app.py#L160)) đang trả `usage.total_cost_usd`, tức số tiền **đã tiêu** ($0.000016), không phải số tiền còn lại. `/me/usage` mới tính đúng (`budget_remaining_usd: 0.999824`).

### Exercise 4.3: Rate limiting (`04-api-gateway/production/rate_limiter.py`)

- **Thuật toán:** **sliding window log**. File ghi là "Sliding Window Counter", nhưng code thực chất lưu **timestamp của từng request** trong một `deque` riêng cho mỗi user (L27). Mỗi lần kiểm tra, nó xoá các timestamp cũ hơn `now − 60s` (L39–40), rồi đếm số còn lại. Đếm được `>= max_requests` thì trả 429 kèm `Retry-After`, nếu không thì `append(now)`.
  - Ưu điểm: chính xác, không bị "bùng nổ" ở ranh giới cửa sổ như fixed window.
  - Nhược điểm: tốn bộ nhớ O(số request) cho mỗi user.
  - Nó khác token bucket ở chỗ không có khái niệm "nạp dần token", và không cho dồn burst vượt limit.
- **Limit:** user thường (`role=user`) được **10 request/60 giây** (L86); admin được **100 request/60 giây** (L87). Header trả về gồm `X-RateLimit-Limit`, `X-RateLimit-Remaining`, `X-RateLimit-Reset`, `Retry-After`.
- **Bypass cho admin:** [app.py:141](04-api-gateway/production/app.py#L141) chọn limiter theo role lấy từ JWT: `limiter = rate_limiter_admin if role == "admin" else rate_limiter_user`. Đăng nhập bằng `teacher` / `teach456` (`role: admin`) sẽ dùng limiter 100 request/phút. Role nằm trong token đã được ký, nên client không tự sửa thành admin được. Nếu muốn admin **hoàn toàn không bị giới hạn**, thêm `if role == "admin": skip`, nhưng vẫn nên giữ một mức trần để chặn trường hợp token admin bị lộ.
- **Hạn chế:** state nằm **trong RAM** của tiến trình (`defaultdict(deque)`). Chạy nhiều instance hoặc `--workers 2` thì mỗi instance đếm riêng, nên limit thực tế tăng gấp N lần. Restart là mất sạch số đếm. Vì vậy Part 6 yêu cầu lưu **state rate limit trong Redis**, ví dụ dùng `ZADD`/`ZREMRANGEBYSCORE`/`ZCARD` trên sorted set, hoặc `INCR` kèm `EXPIRE`.

**Kết quả test** (vòng lặp 20 lần bằng token `student`; đã dùng 1 request ở bước 4.2 nên chỉ còn 9):

```text
$ for i in {1..20}; do curl -s -o /dev/null -w "req $i -> %{http_code}\n" -X POST http://localhost:8000/ask \
    -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d "{\"question\": \"Test $i\"}"; done
req 1 -> 200
req 2 -> 200
...
req 9 -> 200
req 10 -> 429
req 11 -> 429
...
req 20 -> 429

$ curl -i -X POST http://localhost:8000/ask -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"question":"again"}'
HTTP/1.1 429 Too Many Requests
x-ratelimit-limit: 10
x-ratelimit-remaining: 0
x-ratelimit-reset: 1795678620
retry-after: 55
{"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":55}}

$ curl http://localhost:8000/me/usage -H "Authorization: Bearer $TOKEN"
{"user_id":"student","date":"2026-11-26","requests":10,"input_tokens":40,"output_tokens":284,"cost_usd":0.000176,"budget_usd":1.0,"budget_remaining_usd":0.999824,"budget_used_pct":0.0}
```

Tổng cộng đúng **10 request** được 200 (1 ở bước 4.2 và 9 trong vòng lặp), mọi request sau đó bị **429**. `/me/usage` cũng ghi `requests: 10`, tức các request bị 429 **không** tính tiền, vì rate limit được kiểm tra trước cost guard.

### Exercise 4.4: Cost guard

**Bản có sẵn (`04-api-gateway/production/cost_guard.py`):**
- Ghi lại token vào/ra của từng user theo ngày, rồi quy ra USD theo giá GPT-4o-mini ($0.15 cho 1M token vào, $0.60 cho 1M token ra).
- `check_budget()` được gọi **trước** khi gọi LLM ([app.py:145](04-api-gateway/production/app.py#L145)):
  - Tổng chi của toàn hệ thống đạt $10/ngày thì trả **503**.
  - Một user đạt $1/ngày thì trả **402 Payment Required**.
  - Chạm 80% thì ghi log cảnh báo.
- `record_usage()` được gọi **sau** khi gọi LLM, để cộng chi phí thực tế.
- Hạn chế: state nằm trong RAM, nên cũng gặp đúng vấn đề như rate limiter.

Demo 402 với bản có sẵn (budget đặt nhỏ còn $0.001 để thấy nhanh; mỗi lần gọi tốn khoảng $0.00045):

```text
User student at 90% budget                 <- cảnh báo khi chạm 80%
call 1: OK   cost=$0.000450
call 2: OK   cost=$0.000900
call 3: OK   cost=$0.001350               <- lố budget, vì chỉ kiểm tra số ĐÃ tiêu chứ không tính trước lần gọi sắp tới
call 4: HTTP 402 {'error': 'Daily budget exceeded', 'used_usd': 0.00135, 'budget_usd': 0.001, 'resets_at': 'midnight UTC'}
call 5: HTTP 402 ...
```

**Cách mình implement `check_budget` bằng Redis** ($10/tháng/user, reset đầu tháng):

```python
import os
from datetime import datetime, timezone
import redis

MONTHLY_BUDGET_USD = float(os.getenv("MONTHLY_BUDGET_USD", "10"))
r = redis.Redis.from_url(os.getenv("REDIS_URL", "redis://localhost:6379/0"), decode_responses=True)

# Đọc, kiểm tra và cộng trong MỘT bước nguyên tử (Lua chạy đơn luồng trên Redis)
_CHECK_AND_ADD = r.register_script("""
local current = tonumber(redis.call('GET', KEYS[1]) or '0')
local cost    = tonumber(ARGV[1])
local budget  = tonumber(ARGV[2])
if current + cost > budget then
  return 0
end
redis.call('INCRBYFLOAT', KEYS[1], cost)
redis.call('EXPIRE', KEYS[1], tonumber(ARGV[3]))
return 1
""")

def check_budget(user_id: str, estimated_cost: float) -> bool:
    month_key = datetime.now(timezone.utc).strftime("%Y-%m")      # sang tháng mới → key mới = reset
    key = f"budget:{user_id}:{month_key}"
    return bool(_CHECK_AND_ADD(keys=[key], args=[estimated_cost, MONTHLY_BUDGET_USD, 32 * 24 * 3600]))
```

Các quyết định thiết kế:
1. **Key theo tháng** (`budget:<user>:YYYY-MM`). Sang tháng mới thì key tự đổi, nên không cần cron job để reset. Thêm **TTL 32 ngày** để Redis tự dọn key của tháng cũ.
2. **Tính trước chi phí sắp tiêu** (`current + estimated_cost > budget`), không chỉ nhìn số đã tiêu. Nhờ vậy không bị lố budget như call 3 của bản có sẵn ở trên.
3. **Nguyên tử bằng Lua.** Lời giải mẫu trong `CODE_LAB.md` làm `GET` rồi mới `INCRBYFLOAT` ở hai lệnh riêng. Khi nhiều instance cùng xử lý một user, cả hai có thể cùng đọc `current = 9`, cùng thấy hợp lệ, cùng cộng thêm, và vượt budget. Đây là race condition kiểu "kiểm tra rồi mới hành động". Gói cả ba bước vào một script Lua thì Redis chạy chúng liền một mạch, không bị chen ngang.
4. **State nằm trong Redis**, nên mọi instance dùng chung một con số, restart không mất, đúng yêu cầu "stateless" của Part 5 và Part 6.
5. Hàm trả `False` thì endpoint trả **402**. Sau khi gọi LLM xong, nếu chi phí thật khác số ước lượng thì có thể cộng phần chênh lệch bằng `INCRBYFLOAT`.

Test với một container `redis:7-alpine` tạm (mỗi lần gọi tốn $2):

```text
call 1: cost=$2.00 -> OK    spent=$2.00
call 2: cost=$2.00 -> OK    spent=$4.00
call 3: cost=$2.00 -> OK    spent=$6.00
call 4: cost=$2.00 -> OK    spent=$8.00
call 5: cost=$2.00 -> OK    spent=$10.00
call 6: cost=$2.00 -> BLOCK (402)  spent=$10.00     <- không bị cộng thêm khi đã chặn
key: budget:student:2026-11 | TTL (s): 2764800      <- 32 ngày
```

### Checkpoint 4: Tự kiểm tra

- **Xác thực:** API key (`X-API-Key`) đơn giản, hợp cho giao tiếp B2B hoặc nội bộ. JWT stateless, có hạn dùng và mang theo role. Cả hai đều chạy **trước** logic chính thông qua `Depends()`.
- **Rate limit và cost guard bảo vệ hai thứ khác nhau:**
  - Rate limit bảo vệ **tốc độ**: chặn spam, brute-force và DoS, giữ hệ thống không quá tải. Đơn vị đo là số request mỗi phút.
  - Cost guard bảo vệ **tiền**. Một user có thể nằm trong giới hạn 10 request/phút nhưng mỗi request gửi prompt dài 1000 ký tự, chạy suốt 24 giờ, vẫn đốt sạch ngân sách. Ngược lại, có ngân sách cũng không có nghĩa là được phép spam. Đơn vị đo là USD theo token. **Phải có cả hai.**
- **Thứ tự kiểm tra trong `/ask`:** xác thực → rate limit → cost guard → gọi LLM → ghi usage. Request bị chặn ở bước sớm thì không tốn tài nguyên của các bước sau, kết quả là các request bị 429 không bị tính tiền.
- **Cả hai bản mẫu đều lưu state trong RAM**, nên ở Part 6 phải chuyển sang **Redis** thì khi chạy nhiều instance mới đúng.

---

## Part 5: Scaling & Reliability

### Exercise 5.1: Health checks (`05-scaling-reliability/develop/app.py`)

Hai endpoint đã có sẵn trong bản develop:

- **`GET /health` (liveness, L104–144):** trả lời câu hỏi "tiến trình còn sống không". Endpoint trả 200 kèm `uptime_seconds`, `version` và mục `checks.memory` (dùng `psutil`, trên 90% RAM thì báo `degraded`). Endpoint này **không** kiểm tra các thành phần bên ngoài như DB hay Redis. Nếu Redis chết mà `/health` trả lỗi, platform sẽ restart agent liên tục, dù restart cũng không sửa được Redis.
- **`GET /ready` (readiness, L147–168):** trả lời câu hỏi "có nên gửi traffic vào chưa". Endpoint trả **503** khi `_is_ready = False`, tức lúc đang khởi động hoặc **đang tắt**. Bản production (`production/app.py` L208–215) còn `ping` Redis: không ping được thì trả 503, để load balancer ngừng gửi request vào instance đó, còn tiến trình vẫn sống.

Test (chạy app trong container `python:3.11-slim`):

```text
$ curl -i http://localhost:8000/health
HTTP/1.1 200 OK
{"status":"ok","uptime_seconds":59.1,"version":"1.0.0","environment":"development",
 "timestamp":"2026-11-26T07:48:26.232522+00:00","checks":{"memory":{"status":"ok","used_percent":10.0}}}

$ curl -i http://localhost:8000/ready
HTTP/1.1 200 OK
{"ready":true,"in_flight_requests":1}
```

(`in_flight_requests: 1` là chính request `/ready` đang chạy, vì middleware `track_requests` đếm mọi request, kể cả health check.)

### Exercise 5.2: Graceful shutdown

**Cách code xử lý** (develop/app.py):
1. `uvicorn.run(..., timeout_graceful_shutdown=30)` (L198). Khi nhận SIGTERM, uvicorn **ngừng nhận kết nối mới** và chờ các request đang chạy hoàn thành, tối đa 30 giây.
2. Middleware `track_requests` (L72–81) đếm số request đang xử lý (`_in_flight_requests`).
3. Phần shutdown của `lifespan` (L54–66): đặt `_is_ready = False` để `/ready` chuyển sang 503, chờ `_in_flight_requests` về 0 (tối đa 30 giây), rồi mới đóng tài nguyên và thoát.
4. `signal.signal(SIGTERM, handle_sigterm)` (L186) chỉ ghi log. Việc tắt thật do uvicorn đảm nhận.

**Test:** Windows không gửi được SIGTERM, nên mình chạy app trong container Linux và gửi tín hiệu bằng `docker kill --signal SIGTERM`, tương đương `kill -TERM $PID`. Gửi một request `/ask` (mock LLM trễ 3 giây), **0,5 giây sau** thì gửi SIGTERM:

```text
14:48:26.877 SIGTERM sent
request mới sau SIGTERM:
  new request -> refused                       <- không nhận request mới
long request -> HTTP 200 sau 3.033991s         <- request đang chạy VẪN hoàn thành
container state: exited exit=0                 <- thoát sạch, không bị SIGKILL

--- docker logs ---
07:48:29.358 INFO:     Shutting down
07:48:29.358 INFO:     172.17.0.1:36008 - "POST /ask?question=Long%20task HTTP/1.1" 200 OK
07:48:29.458 INFO:     Waiting for application shutdown.
07:48:29.458 INFO 🔄 Graceful shutdown initiated...
07:48:29.458 INFO ✅ Shutdown complete
07:48:29.458 INFO:     Application shutdown complete.
07:48:29.458 INFO:     Finished server process [1]
07:48:29.458 INFO Received signal 15 — uvicorn will handle graceful shutdown
```

**Kết luận:** request đang chạy **có hoàn thành** (200), tiến trình thoát với mã 0.

**Ba điều quan sát thêm:**
- Dòng `Shutting down` xuất hiện **sau** khi request 3 giây chạy xong (lúc 29.358), không phải ngay lúc gửi SIGTERM (26.877). Lý do: `ask()` gọi `time.sleep()` **đồng bộ** bên trong `async def`, làm **block cả event loop**, nên uvicorn chỉ xử lý được tín hiệu khi request xong. Cũng vì vậy mà trong lúc đó `/health` không trả lời được. Ở production nên dùng `await asyncio.sleep()` (hoặc client LLM async), hoặc khai báo endpoint bằng `def` để FastAPI chạy nó trong threadpool.
- Dòng `Received signal 15` của handler tự viết được in **cuối cùng**. Uvicorn tự thay handler SIGTERM bằng handler của nó, đến khi tắt xong mới gọi lại handler cũ. Vì vậy logic dọn dẹp nên đặt ở **`lifespan` shutdown**, không đặt trong `signal.signal`.
- Dockerfile phải dùng CMD dạng exec (`CMD ["python", ...]`, hoặc `exec` trong `sh -c`) để Python là PID 1 và nhận được SIGTERM. Nếu không, `docker stop` chờ 10 giây rồi SIGKILL, request bị cắt ngang.

### Exercise 5.3: Stateless design (`05-scaling-reliability/production/app.py`)

**Anti-pattern:** `conversation_history = {}` nằm trong RAM của từng tiến trình. Khi có 3 instance sau load balancer, request 1 của user A có thể vào instance 1 còn request 2 vào instance 2. Instance 2 không có history của A, nên cuộc hội thoại bị mất. Restart hay deploy cũng xoá sạch state, và lệnh scale bị giới hạn bởi state.

**Cách bản production làm stateless:**
- Toàn bộ session được lưu vào Redis: `save_session()` gọi `SETEX session:<id> 3600 <json>` (L59–65), có **TTL 1 giờ** để tự dọn. `load_session()` gọi `GET session:<id>` (L68–73).
- `append_to_history()` (L76–90) đọc session, thêm message, **chỉ giữ 20 message gần nhất**, rồi ghi lại.
- Client giữ `session_id` và gửi kèm mỗi request. Agent không giữ gì trong RAM giữa các request, nên **instance nào cũng phục vụ được bất kỳ request nào**. Field `served_by: INSTANCE_ID` trong response cho thấy rõ điều này.
- `/ready` ping Redis, không có Redis thì trả 503.

**Hạn chế còn lại trong code mẫu** (cần sửa ở Part 6):
1. Nếu không kết nối được Redis lúc khởi động, app **lặng lẽ quay về `_memory_store` trong RAM** (L42–45), tức trở lại anti-pattern. Production nên fail fast hoặc để `/ready` trả 503.
2. `append_to_history` đọc rồi mới ghi (GET rồi SETEX), nên hai request đồng thời của cùng một session có thể ghi đè nhau. Dùng `RPUSH` + `LTRIM` trên một Redis list thì mỗi thao tác là nguyên tử.
3. `turn` bị lệch 1: session mới trả `turn=2`, vì câu hỏi đã được append vào history trước khi đếm (L140 so với L154).

### Exercise 5.4: Load balancing

```bash
cd 05-scaling-reliability/production
touch .env.local                                   # đã có trong .gitignore
docker compose -p k5-day14-scaling up -d --build --scale agent=3
```

```text
NAME                       STATUS                    PORTS
k5-day14-scaling-agent-1   Up 9 seconds (healthy)    8000/tcp
k5-day14-scaling-agent-2   Up 9 seconds (healthy)    8000/tcp
k5-day14-scaling-agent-3   Up 9 seconds (healthy)    8000/tcp
k5-day14-scaling-nginx-1   Up 9 seconds              0.0.0.0:8080->80/tcp
k5-day14-scaling-redis-1   Up 19 seconds (healthy)   6379/tcp
```

**Gửi 10 request** vào `POST http://localhost:8080/chat`. Header `X-Served-By` do Nginx thêm vào, cho biết IP của instance đã xử lý:

```text
req  1 -> 200  served_by=instance-84eb2a  upstream=172.20.0.4:8000  storage=redis
req  2 -> 200  served_by=instance-09f081  upstream=172.20.0.3:8000  storage=redis
req  3 -> 200  served_by=instance-5f5708  upstream=172.20.0.5:8000  storage=redis
req  4 -> 200  served_by=instance-84eb2a  upstream=172.20.0.4:8000  storage=redis
req  5 -> 200  served_by=instance-09f081  upstream=172.20.0.3:8000  storage=redis
req  6 -> 200  served_by=instance-5f5708  upstream=172.20.0.5:8000  storage=redis
req  7 -> 200  served_by=instance-84eb2a  upstream=172.20.0.4:8000  storage=redis
req  8 -> 200  served_by=instance-09f081  upstream=172.20.0.3:8000  storage=redis
req  9 -> 200  served_by=instance-5f5708  upstream=172.20.0.5:8000  storage=redis
req 10 -> 200  served_by=instance-84eb2a  upstream=172.20.0.4:8000  storage=redis
phân bố: {'instance-84eb2a': 4, 'instance-09f081': 3, 'instance-5f5708': 3}
```

`docker compose -p k5-day14-scaling logs agent`, đếm số dòng `POST /chat` theo instance (gồm cả 5 request của `test_stateless.py`):

```text
      5 agent-1
      6 agent-2
      4 agent-3
```

**Nhận xét:** Nginx chia request theo kiểu **round-robin**, xoay vòng đều A → B → C → A... Docker DNS phân giải tên `agent` ra cả 3 IP container, và Nginx coi mỗi IP là một server trong `upstream agent_cluster`.

**Thử failover:** `docker stop k5-day14-scaling-agent-1` (gửi SIGTERM), rồi tiếp tục gửi request **cùng một session**:

```text
agent-1 stopped (SIGTERM). Running agents: k5-day14-scaling-agent-2 k5-day14-scaling-agent-3
req  1 -> 200  served_by=instance-5f5708  turn=3
req  2 -> 200  served_by=instance-84eb2a  turn=4
req  3 -> ERROR timed out                      <- client timeout 15s
req  4 -> 200  served_by=instance-5f5708  turn=5
req  5 -> 200  served_by=instance-84eb2a  turn=6
req  6 -> ERROR timed out

# Đo lại với timeout dài hơn:
req 1 -> HTTP 200  time=0.122223s
req 2 -> HTTP 200  time=3.518124s              <- Nginx thử IP chết, lỗi, rồi retry instance khác
req 3 -> HTTP 200  time=0.158652s

nginx: connect() failed (113: Host is unreachable) while connecting to upstream,
       upstream: "http://172.20.0.3:8000/chat"
```

- **Traffic chuyển sang instance còn sống:** `proxy_next_upstream error timeout http_503` cùng `proxy_next_upstream_tries 3` khiến Nginx, khi kết nối tới IP của agent-1 bị lỗi, tự thử lại instance khác, và client vẫn nhận 200.
- **Không mất state:** `turn` vẫn tăng liên tục (3, 4, 5, 6) dù request chạy qua các instance khác nhau.
- **Điểm yếu:** request rơi vào IP đã chết phải chờ khoảng **3,5 giây** mới được retry. Trong lần thử đầu, 2 request vượt quá 15 giây timeout của client. Nguyên nhân: open-source Nginx chỉ phân giải `agent` **một lần lúc khởi động**, nên vẫn giữ IP cũ. Dòng `resolver 127.0.0.11 valid=10s` không có tác dụng với `server` nằm trong khối `upstream`. Cách cải thiện: đặt `proxy_connect_timeout 1s`, thêm `max_fails=1 fail_timeout=10s` để loại nhanh server lỗi, hoặc dùng biến trong `proxy_pass` để buộc Nginx phân giải lại theo DNS. Cũng có thể dùng load balancer có health check chủ động, như Traefik, Nginx Plus hoặc K8s Service.

### Exercise 5.5: Test stateless

```text
$ python test_stateless.py
============================================================
Stateless Scaling Demo
============================================================

Session ID: caa47193-bde5-4d4c-8caa-a76f43a9ace1

Request 1: [instance-84eb2a]
  Q: What is Docker?
Request 2: [instance-09f081]
  Q: Why do we need containers?
Request 3: [instance-5f5708]
  Q: What is Kubernetes?
Request 4: [instance-84eb2a]
  Q: How does load balancing work?
Request 5: [instance-09f081]
  Q: What is Redis used for?
------------------------------------------------------------
Total requests: 5
Instances used: {'instance-84eb2a', 'instance-09f081', 'instance-5f5708'}
✅ All requests served despite different instances!

--- Conversation History ---
Total messages: 10
  [user]: What is Docker?...
  [assistant]: Container là cách đóng gói app để chạy ở mọi nơi. Build once...
  [user]: Why do we need containers?...
  ...
  [user]: What is Redis used for?...
  [assistant]: Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đ...

✅ Session history preserved across all instances via Redis!
```

**Giải thích kết quả:**
- 5 câu hỏi trong **cùng một session** lần lượt đi qua **cả 3 instance** khác nhau. Vậy mà history vẫn đủ **10 message** (5 câu hỏi của user, 5 câu trả lời của agent), đúng thứ tự.
- Lý do: không instance nào giữ state. Mỗi request, instance đọc history từ Redis (`GET session:<id>`), thêm message rồi ghi lại (`SETEX`). Redis là nguồn dữ liệu duy nhất mà cả 3 instance dùng chung.
- Nếu state nằm trong RAM: request 2 vào instance-09f081 sẽ không thấy câu hỏi 1, và `/history` chỉ trả về phần nhỏ đã lưu trên instance xử lý request đó.
- Script này **không** tự tắt instance nào (README lưu ý số 7). Phần "tắt một instance" mình đã tự làm ở mục failover của Exercise 5.4: sau khi stop agent-1, session vẫn còn nguyên (`count = 10` cho session thứ hai), và Redis vẫn giữ key `session:*` với TTL khoảng 3586 giây.

Dọn stack: `docker compose -p k5-day14-scaling down`.

### Checkpoint 5: Tự kiểm tra

- **Liveness khác readiness:**
  - `/health` (liveness) trả lời "tiến trình còn sống không". Không sống thì platform **restart** container. Endpoint này không nên phụ thuộc vào Redis hay DB.
  - `/ready` (readiness) trả lời "có nên gửi traffic vào không". Trả 503 thì load balancer **tạm ngừng gửi request**, không restart. Trường hợp dùng: lúc khởi động, lúc đang tắt, và khi mất Redis.
  - Vì vậy ở Part 6, khi Redis chết thì `/health` vẫn phải trả 200 còn `/ready` phải trả 503.
- **Graceful shutdown:** khi nhận SIGTERM, ngừng nhận request mới, cho `/ready` trả 503, chờ các request đang chạy xong, đóng kết nối rồi thoát với mã 0. Đã chứng minh: request 3 giây vẫn nhận 200 dù SIGTERM gửi lúc 0,5 giây.
- **Vì sao state trong RAM hỏng khi có nhiều instance:** mỗi instance có RAM riêng, mà load balancer xoay vòng request giữa chúng. Đã chứng minh: 5 request vào 3 instance, history vẫn đủ nhờ Redis.
- **Load balancing:** Nginx dùng round-robin qua Docker DNS, và tự retry sang instance khác khi một instance chết (`proxy_next_upstream`). Request rơi đúng lúc instance chết sẽ bị chậm vài giây.

---

## Part 6: Final Project (`06-lab-complete/`)

### Kết quả `check_production_ready.py`

Chạy bản đầy đủ (có build Docker) trong **WSL2 Ubuntu 24.04**, Python 3.12.3, `os.name == "posix"`, Docker 29.9.3:

```bash
cd 06-lab-complete
python check_production_ready.py
```

```text
================================================================
  📋 Checklist Deliverable
     ✅ Dockerfile (multi-stage, < 500 MB)
     ✅ docker-compose.yml (agent + redis)
     ✅ .dockerignore
     ✅ Health check endpoint (GET /health)
     ✅ Readiness endpoint (GET /ready)
     ✅ API Key authentication
     ✅ Rate limiting
     ✅ Cost guard
     ✅ Config từ environment variables
     ✅ Structured logging
     ✅ Graceful shutdown
     ✅ Public URL ready (Railway / Render config)
----------------------------------------------------------------
  Result: 12/12 tiêu chí đạt · 43/43 checks passed
  🎉 PASS 12/12 — PRODUCTION READY! Deploy nào!
================================================================
```

Một số con số trong phần chi tiết: build image mất 45 giây, **image 183 MB**; rate limit trả **429 sau 5 request** (với `RATE_LIMIT_PER_MINUTE=5`); restart agent xong vẫn bị 429, chứng tỏ state nằm trong Redis; cost guard trả 402 ngay ở request đầu tiên; có 17 dòng log JSON hợp lệ; gửi SIGTERM khi đang có request thì request vẫn 200 và tiến trình thoát với exit 0; `docker stop` tắt êm trong **0,7 giây**, exit 0.

### Thiết kế từng phần

| Tiêu chí | File | Cách làm |
|---|---|---|
| 9. Config | `app/config.py` | Dataclass `Settings` đọc `PORT`, `ENVIRONMENT`, `AGENT_API_KEY`, `REDIS_URL`, `RATE_LIMIT_PER_MINUTE`, `DAILY_BUDGET_USD`, `MONTHLY_BUDGET_USD` bằng `os.getenv`. **Secret không có giá trị mặc định.** `validate()` dừng app ngay khi khởi động nếu `ENVIRONMENT=production` mà thiếu `AGENT_API_KEY`. `.env.example` liệt kê đủ các biến |
| 6. API key | `app/auth.py` | `APIKeyHeader("X-API-Key")`. **Thiếu hoặc sai key đều trả 401** (bản mẫu Part 4 trả 403 khi sai). So sánh bằng `hmac.compare_digest` để chống timing attack. Server chưa cấu hình key thì từ chối tất cả (fail closed). Key được hash sha256 thành `key_id` để làm key Redis và ghi log, nên key thật không bao giờ xuất hiện ở hai nơi đó |
| 4, 5. Health, Ready | `app/main.py`, `app/redis_client.py` | `/health` luôn trả 200, không phụ thuộc Redis. `/ready` trả 503 khi đang tắt (`_is_ready=False`) hoặc khi `redis.ping()` lỗi. Client Redis tạo bằng `from_url` (không kết nối lúc import, nên app vẫn khởi động được khi chưa có Redis), với `socket_connect_timeout=1` để `/ready` trả 503 nhanh thay vì treo |
| 7. Rate limit | `app/rate_limiter.py` | Sliding window log trên Redis sorted set `ratelimit:<key_id>`. Trong **một script Lua nguyên tử**: `ZREMRANGEBYSCORE` (bỏ request cũ hơn 60 giây), `ZCARD` (đếm), nếu đã đủ `limit` thì trả 429 kèm `Retry-After` tính từ request cũ nhất, ngược lại `ZADD` + `PEXPIRE`. Nhờ nguyên tử nên 2 worker hay nhiều instance không đếm lố |
| 8. Cost guard | `app/cost_guard.py` | `check_budget()` chạy **trước** khi gọi LLM: `MGET cost:daily:YYYY-MM-DD cost:monthly:YYYY-MM`, đạt budget thì trả 402. `record_cost()` chạy **sau** khi gọi LLM: tính token (giá gpt-4o-mini), cộng vào hai key bằng `INCRBYFLOAT` trong một pipeline, có TTL 2 ngày và 32 ngày. Sang ngày hoặc tháng mới thì key mới, nên budget tự reset |
| 10. Logging | `app/main.py` | `JsonFormatter` tự viết, ghi mỗi dòng một JSON (`ts`, `lvl`, `event` cộng các field). Middleware ghi `request` (method, path, status, ms) cho mọi request, và `llm_call` (token, cost, llm_ms). **Không ghi API key hay nội dung câu hỏi** |
| 11. Graceful shutdown | `app/main.py`, `Dockerfile` | Để uvicorn tự xử lý SIGTERM (ngừng nhận request mới, chờ request đang chạy xong), rồi `lifespan` sau `yield` đặt `_is_ready=False` và đóng Redis. **Không** tự `signal.signal(SIGTERM)`, để khỏi đè handler của uvicorn (đã thấy ở Part 5: handler tự viết chỉ chạy lúc cuối). Thêm `--timeout-graceful-shutdown 8` để thoát trước mốc SIGKILL 10 giây của `docker stop`. Endpoint `/ask` khai báo bằng `def` (không phải `async def`) nên mock LLM chạy trong threadpool, không chặn event loop |
| Xử lý lỗi | `app/main.py` | Pydantic validate input: thiếu `question`, rỗng hoặc dài hơn 2000 ký tự, JSON hỏng đều trả 422. `RedisError` trả **503** `{"detail":"State store unavailable"}` kèm `Retry-After`. Mọi exception khác trả **500** `{"detail":"Internal server error"}`; stack trace chỉ ghi vào log JSON, **không trả về client** |
| 1. Dockerfile | `Dockerfile` | Stage `builder` tạo venv `/opt/venv` và `pip install` (copy `requirements.txt` trước để tận dụng cache). Stage `runtime` dùng `python:3.11-slim` sạch, chỉ copy venv, `app/`, `utils/`, chạy bằng user `app` (không phải root), có `HEALTHCHECK` gọi `/health`. `CMD ["sh","-c","exec uvicorn ... --port ${PORT:-8000} --workers ${WEB_CONCURRENCY:-2}"]`: `exec` làm uvicorn thành PID 1, `PORT` lấy từ platform. Không cần gcc vì `psutil` có sẵn wheel. Kết quả 183 MB |
| 2. Compose | `docker-compose.yml` | `agent` (build từ Dockerfile, `REDIS_URL=redis://redis:6379/0`, `depends_on: redis: service_healthy`, `env_file: .env` với `required: false`) cộng `redis:7-alpine` (healthcheck `redis-cli ping`, AOF, volume) |
| 3. `.dockerignore` | `.dockerignore` | Loại trừ `.env`, `.env.*` (giữ lại `.env.example`), `__pycache__`, `*.pyc`, `venv`, `.venv`, `.git`, `benchmark-observability/`, `*.md`, script chấm |
| 12. Deploy | `railway.toml`, `render.yaml` | Railway: `builder = "DOCKERFILE"`, `healthcheckPath = "/health"`, restart khi lỗi. Render: `type: web`, `runtime: docker`, `healthCheckPath: /health`, `AGENT_API_KEY` dùng `generateValue: true`, `REDIS_URL` lấy từ service `keyvalue` qua `fromService` |

### Test thủ công với `docker compose` (agent + Redis)

```text
$ docker compose -p k5-day14-lab up -d --build
SERVICE   STATUS                           PORTS
agent     Up 1 second (health: starting)   0.0.0.0:8000->8000/tcp
redis     Up 6 seconds (healthy)           6379/tcp

health  -> 200
ready   -> 200
no key  -> 401
bad key -> 401
ok key  -> {"question":"What is deployment?","answer":"Deployment là quá trình đưa code từ máy bạn lên server để người khác dùng được.",
            "usage":{"input_tokens":6,"output_tokens":32,"cost_usd":2.01e-05,"requests_remaining":9}}  [200]

# Xử lý lỗi — mã lỗi rõ ràng, không có stack trace
JSON hỏng        -> {"detail":[{"type":"json_invalid","loc":["body",13],"msg":"JSON decode error",...}]}  [422]
thiếu question   -> {"detail":[{"type":"missing","loc":["body","question"],"msg":"Field required",...}]}  [422]
question rỗng    -> [422]
question > 2000  -> [422]
sai method GET   -> {"detail":"Method Not Allowed"}  [405]

# Rate limit 10/phút (đã dùng 1 request ở trên)
200 200 200 200 200 200 200 200 200 429 429
HTTP/1.1 429 Too Many Requests
retry-after: 58
{"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":58}}

# docker compose stop redis
health -> 200                                                    <- liveness không phụ thuộc Redis
ready  -> {"detail":"Redis not reachable"}  [503]                <- load balancer ngừng gửi traffic vào
ask    -> HTTP/1.1 503  retry-after: 5  {"detail":"State store unavailable, retry later"}   <- không lộ trace
# docker compose start redis
ready sau khi Redis lên lại -> 200
```

Log JSON của agent (mỗi dòng là một object):

```json
{"ts": "2026-11-26T08:31:04.080+00:00", "lvl": "INFO", "logger": "agent", "event": "startup", "env": "staging", "version": "1.0.0", "redis_ok": true, "rate_limit_per_minute": 10}
{"ts": "2026-11-26T08:31:04.867+00:00", "lvl": "INFO", "logger": "agent", "event": "llm_call", "key_id": "7cd1be5d6476a83b", "user_id": null, "input_tokens": 6, "output_tokens": 32, "cost_usd": 2.01e-05, "llm_ms": 132.5}
```

(Dòng `startup` xuất hiện 2 lần vì có 2 uvicorn worker. `key_id` là hash của API key, không phải key thật.)

---

## Part 7: Benchmark & Observability

> Số liệu load test, eval và phân tích nằm trong [`BENCHMARK_REPORT.md`](BENCHMARK_REPORT.md). Mục này chỉ trả lời các câu hỏi của Exercise 7.1.

### Exercise 7.1: Đọc metrics của agent

Chạy v1 (`AGENT_VERSION=v1 PORT=8001`) và v2 (`AGENT_VERSION=v2 PORT=8002`), gọi một lần `/ask` với câu *"Prometheus thu thập metrics như thế nào?"* (v2 trả đúng tài liệu về Prometheus; v1 trả câu chung chung), rồi đọc `curl -s http://localhost:8002/metrics | grep -v "^#"`.

**1. Ví dụ cho mỗi loại metric (lấy từ output thật):**

| Loại | Ví dụ trong output | Ý nghĩa |
|---|---|---|
| **Counter** (chỉ tăng) | `http_requests_total{method="POST",route="/ask",status="200"} 1.0`, `llm_tokens_total{model="mock-llm-small",type="input"} 91.0`, `llm_cost_usd_total{model="mock-llm-small"} 4.665e-05` | Đếm dồn từ lúc agent khởi động. Muốn ra "mỗi giây" thì dùng `rate()` |
| **Gauge** (lên xuống) | `agent_in_flight_requests 0.0`, `agent_info{model="mock-llm-small",version="v2"} 1.0` | Giá trị tại một thời điểm: số request đang xử lý, phiên bản đang chạy |
| **Histogram** (đếm theo bucket) | `http_request_duration_seconds_bucket{le="0.2",method="POST",route="/ask"} 1.0` (request `/ask` mất khoảng 177 ms nên rơi vào bucket ≤ 0,2 s), kèm `_sum 0.1773` và `_count 1.0` | Từ các bucket tính được percentile bằng `histogram_quantile(0.95, rate(..._bucket[5m]))` |

**2. Nếu dùng `request.url.path` (URL thật) làm label `route` thì sao?**

Mình gọi thử `/wp-admin` và `/.env`. Với code hiện tại, hai request đó được **gộp chung** vào một series:

```text
http_requests_total{method="GET",route="unmatched",status="404"} 2.0
```

Nếu dùng URL thật, **mỗi URL lạ sẽ tạo ra một time series mới** cho `http_requests_total`, và **12 series nữa** cho histogram latency (11 bucket cộng `+Inf`, chưa tính `_sum` và `_count`). Một bot quét hàng nghìn URL ngẫu nhiên (`/a1b2c3`...) sẽ đẻ ra hàng chục nghìn series. Đó là **bùng nổ cardinality**:
- RAM của Prometheus tăng theo số series, đến mức OOM.
- Query và dashboard chậm đi.
- Chi phí lưu trữ tăng.
- Trang `/metrics` của agent phình to.

Kẻ tấn công còn có thể **cố ý** làm sập hệ thống giám sát theo cách này. Vì vậy label chỉ được dùng **giá trị hữu hạn và ít**, như route template (`/ask`), status, model; tuyệt đối không dùng user_id, request_id hay nội dung câu hỏi.

**3. Nhiệm vụ: thêm metric `agent_question_length_chars`.**

Đã thêm vào `06-lab-complete/benchmark-observability/develop/app.py`, kiểu `Histogram` với buckets `(20, 50, 100, 200, 500, 1000, 2000)`, gọi `QUESTION_LENGTH.observe(len(body.question))` ở đầu `/ask`. Output sau một câu hỏi dài 40 ký tự:

```text
agent_question_length_chars_bucket{le="20.0"} 0.0
agent_question_length_chars_bucket{le="50.0"} 1.0
...
agent_question_length_chars_count 1.0
agent_question_length_chars_sum 40.0
```

Dùng Histogram chứ không dùng label `length="40"`, vì độ dài có vô số giá trị, làm label thì sẽ bùng nổ cardinality như câu 2.

---

## AI log

**Công cụ:** Claude Code (Claude Opus 5.5), dùng trong VS Code xuyên suốt CP1–CP8.

**Cách làm việc:** mình giao từng checkpoint cho AI. AI đọc đề, chạy lệnh, viết code và tài liệu. Sau mỗi CP, mình yêu cầu AI giải thích lại từng bước để hiểu và trả lời được khi Lab Coach hỏi. Mọi số liệu trong bài đều là output lệnh chạy trên máy mình, không có số ước lượng.

| CP | Hỏi AI | AI làm / đưa ra | Mình làm và kiểm tra |
|---|---|---|---|
| CP1–CP2 (Part 1–2) | Chạy và trả lời Exercise 1.1–2.4 | Chạy bản develop và production, build 2 image, chạy stack Compose; viết câu trả lời | Đọc phần giải thích; đối chiếu số đo MB (1154,3 so với 162,9) với `docker images` |
| CP3 (Part 4) | Chạy Exercise 4.1–4.4 | Test 401/403/200/429; viết cost guard bằng Redis + Lua | Xem vòng lặp curl ra 429; hiểu vì sao bản mẫu trả 403 khi sai key, còn Part 6 phải trả 401 |
| CP4 (Part 5) | Chạy Exercise 5.1–5.5 | Test SIGTERM trong container, scale 3 instance, thử failover | Xem output `test_stateless.py`: 5 request đi qua 3 instance mà history vẫn đủ |
| Môi trường | Cần cài gì cho CP5–CP7 | Cài Ubuntu WSL, Node.js, Railway CLI | **Tự tạo user Ubuntu, bật WSL integration trong Docker Desktop** |
| CP5 (Part 6) | Hoàn thành `06-lab-complete/` | Viết toàn bộ code các TODO (config, auth, rate limit, cost guard, Dockerfile...) | Đọc giải thích từng file; **script chấm `PASS 12/12` chạy trong WSL trên máy mình**, không sửa script chấm |
| CP6 (Part 3) | Deploy lên Railway | Tạo project và Redis, đặt biến môi trường, deploy, viết `DEPLOYMENT.md` | **Tự đăng nhập Railway**; hỏi lại khi mở URL không thấy giao diện (hiểu ra agent là API); **phát hiện và yêu cầu chỉ push lên repo của mình**; tự chụp ảnh dashboard Railway |
| CP7–CP8 (Part 7) | Benchmark, eval, observability | Chạy load test, eval, sửa KB, dựng stack, làm thí nghiệm alert, chụp 4 ảnh bằng Chrome headless | Đọc phân tích; hiểu vì sao SLO đặt theo p95/p99 và vì sao scale không tăng RPS |

**Lỗi AI tự phát hiện và sửa:**
- Lệnh `docker compose run locust` tự reset số replica, làm sai benchmark scaling. Đã đo lại với `--no-deps`.
- Dockerfile mẫu Part 7 thiếu `PYTHONUSERBASE`.
- 12 span Jaeger bị lệch do đồng hồ VM nhảy.

**Secret:** API key Railway do AI sinh ngẫu nhiên, chỉ đặt bằng biến môi trường trên Railway. Đã quét toàn repo trước mỗi lần push: không có key hay `.env`.
