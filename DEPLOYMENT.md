# Deployment Information

## Public URL

**https://agent-production-6a3d6163.up.railway.app**

Đây là agent Part 6 (`06-lab-complete/`), deploy kèm Redis trên cùng project Railway.

## Platform

**Railway**: project `k5-day14-agent`, environment `production`, gồm 2 service:

| Service | Nguồn | Vai trò |
|---|---|---|
| `agent` | `railway up` từ thư mục `06-lab-complete/` (build bằng `Dockerfile`, cấu hình trong `railway.toml`) | FastAPI agent, 2 uvicorn worker, healthcheck `/health` |
| `Redis` | Railway Redis database | State của rate limit và cost guard; agent kết nối qua mạng nội bộ `redis.railway.internal:6379` |

Các lệnh đã dùng để deploy:

```bash
cd 06-lab-complete
railway login
railway init --name k5-day14-agent
railway add --database redis
railway add --service agent \
  --variables "AGENT_API_KEY=<random 32 bytes>" \
  --variables 'REDIS_URL=${{Redis.REDIS_URL}}' \
  --variables "ENVIRONMENT=production" --variables "RATE_LIMIT_PER_MINUTE=10" \
  --variables "DAILY_BUDGET_USD=1.0" --variables "MONTHLY_BUDGET_USD=10.0" --variables "WEB_CONCURRENCY=2"
railway up --service agent --ci
railway domain --service agent
```

## Test Commands

Đặt biến trước khi chạy: `BASE` là URL ở trên, `AGENT_API_KEY` là key đã đặt trên Railway (xem bằng `railway variables --service agent`; key **không** ghi trong repo). Mỗi lệnh chỉ in ra mã HTTP, nên chụp màn hình không lộ key.

```bash
BASE=https://agent-production-6a3d6163.up.railway.app

curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/health"     # 200
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/ready"      # 200
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -d '{"question":"Hello"}'   # 401
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -H "X-API-Key: $AGENT_API_KEY" -d '{"question":"Hello"}'   # 200
```

Kết quả chạy ngày 2026-11-26:

```text
200
200
401
200
```

### Health check

```bash
curl https://agent-production-6a3d6163.up.railway.app/health
# {"status":"ok","version":"1.0.0","timestamp":"2026-11-26T08:51:32.818554+00:00"}

curl https://agent-production-6a3d6163.up.railway.app/ready
# {"ready":true,"redis":"ok"}        <- đã kết nối được Redis trên Railway
```

### API test (có xác thực)

```bash
curl -X POST https://agent-production-6a3d6163.up.railway.app/ask \
  -H "X-API-Key: $AGENT_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"user_id": "test", "question": "What is deployment?"}'
# {"question":"What is deployment?","answer":"Deployment là quá trình đưa code từ máy bạn lên server để người khác dùng được.",
#  "usage":{"input_tokens":6,"output_tokens":32,"cost_usd":2.01e-05,"requests_remaining":8}}
```

### Rate limit trên cloud (`RATE_LIMIT_PER_MINUTE=10`)

```text
$ for i in $(seq 1 11); do curl -s -o /dev/null -w "%{http_code} " -X POST "$BASE/ask" -H 'Content-Type: application/json' -H "X-API-Key: $AGENT_API_KEY" -d '{"question":"hi"}'; done
200 200 200 200 200 200 200 200 429 429 429
```

(2 request đã dùng ở các lệnh phía trên, nên 8 request tiếp theo được 200, từ request thứ 11 trong phút đó trở đi là 429.)

`/docs` trả **404**, vì `ENVIRONMENT=production` tắt Swagger UI.

### Script chấm với URL public

```bash
cd 06-lab-complete
python check_production_ready.py --public-url https://agent-production-6a3d6163.up.railway.app
```

```text
     ✅ Public URL: GET https://agent-production-6a3d6163.up.railway.app/health → 200
...
  Result: 12/12 tiêu chí đạt · 44/44 checks passed
  🎉 PASS 12/12 — PRODUCTION READY! Deploy nào!
```

## Environment Variables Set

Tất cả đặt trên Railway (service `agent` → Variables), **không ghi trong code hay repo**:

| Biến | Giá trị | Ghi chú |
|---|---|---|
| `AGENT_API_KEY` | *(secret, 43 ký tự ngẫu nhiên từ `secrets.token_urlsafe(32)`)* | Bắt buộc. Thiếu biến này thì `ENVIRONMENT=production` sẽ dừng app ngay khi khởi động |
| `REDIS_URL` | `${{Redis.REDIS_URL}}` | Tham chiếu biến của service Redis, Railway tự điền URL nội bộ cùng mật khẩu |
| `ENVIRONMENT` | `production` | Tắt `/docs`, bật kiểm tra bắt buộc `AGENT_API_KEY` |
| `RATE_LIMIT_PER_MINUTE` | `10` | Số request / 60 giây cho mỗi API key |
| `DAILY_BUDGET_USD` | `1.0` | Cost guard theo ngày, vượt thì trả 402 |
| `MONTHLY_BUDGET_USD` | `10.0` | Cost guard theo tháng |
| `WEB_CONCURRENCY` | `2` | Số uvicorn worker (CMD trong Dockerfile đọc biến này) |
| `PORT` | *(Railway tự cấp)* | CMD lắng nghe `${PORT:-8000}` |

## Screenshots

- [Deployment dashboard](screenshots/dashboard.png): Railway project `k5-day14-agent` với 2 service `agent` và `Redis`
- [Service running](screenshots/running.png): deployment của `agent` ở trạng thái Active, healthcheck `/health` đã qua
- [Test results](screenshots/test.png): output 4 lệnh tự kiểm (200 / 200 / 401 / 200)
