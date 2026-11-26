# Benchmark & Observability Report — Day 14

> Mọi con số lấy từ report JSON trong `reports/` (và CSV / screenshot ở phần production), không ước lượng.

**Họ tên:** Pham Minh Tam (2A202604097, K5-L3B)
**Ngày chạy:** 2026-11-26
**Môi trường:** Laptop Intel Core i5-11400H (6 nhân / 12 luồng), RAM 15,7 GB · Windows 11 + WSL2 Ubuntu 24.04 (12 vCPU, 7,6 GB) · Python 3.12.3 · Docker Desktop 29.9.3. Agent và load test chạy cùng máy, trong WSL2.

---

## 1. SLO của agent

| SLI | SLO | Lý do chọn ngưỡng này |
|---|---|---|
| p95 latency `/ask` | < **500 ms** | LLM mock mất khoảng 120–180 ms cho mỗi call, cộng 20 ms retrieval, nên p50 đo được khoảng 190 ms. Mức 500 ms chừa khoảng 2,5 lần p50 cho jitter và hàng đợi, nhưng vẫn "tức thì" với người dùng chat. Đây cũng là mặc định của `load_test.py` (`--slo-p95-ms 500`), nên các bảng bên dưới đối chiếu với ngưỡng này |
| Error rate `/ask` | < **2 %** | Mock có `MOCK_ERROR_RATE=1%` lỗi upstream. Đặt SLO 2% cho phép chịu được lỗi nền của nhà cung cấp LLM mà vẫn báo động khi lỗi tăng gấp đôi. Error budget là 2% số request, khoảng 6 lỗi trên 300 request |
| Accuracy trên golden dataset | ≥ **85 %** (CI); release thì ≥ 100% và không regression | 85% là ngưỡng chặn merge trong CI (`.github/workflows/eval.yml`), đủ khoan dung cho thay đổi nhỏ của prompt. Trước khi release thì yêu cầu 23/23 câu đúng và **không có câu nào bị regression** so với baseline (`--min-accuracy 1.0 --baseline`) |

---

## 2. Benchmark hiệu năng (develop, `load_test.py`)

### 2.1 Concurrency vs latency (agent v2)

Lệnh: `python load_test.py --url http://localhost:8002 --requests 300 --concurrency <c> --out reports/load_v2_c<c>.json`

| Concurrency | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Error rate | SLO |
|---|---|---|---|---|---|---|
| 1 | 4.6 | 188.9 | 217.4 | 1674.5 | 1.00% (3/300) | ✅ PASS |
| 10 | 36.72 | 191.0 | 218.6 | 1684.9 | 0.33% (1/300) | ✅ PASS |
| 50 | 106.03 | 196.3 | 240.0 | 1704.2 | 2.00% (6/300) | ✅ PASS |
| 100 | 74.22 | 274.4 | 2093.3 | 2264.2 | 1.33% (4/300) | ❌ FAIL (p95) |

(Nguồn: `reports/load_v2_c1.json`, `load_v2_c10.json`, `load_v2_c50.json`, `load_v2_c100.json`. Lỗi đều là 503 do mock LLM lỗi ngẫu nhiên khoảng 1%.)

**Nhận xét: RPS có tăng tuyến tính theo concurrency không?**

- **Từ c=1 đến c=10 gần như tuyến tính.** Theo định luật Little, RPS ≈ concurrency / latency. Với c=1: 1 / 0,2185 s ≈ 4,6 RPS, khớp đúng số đo. Với c=10: lý thuyết khoảng 42 RPS, đo được 36,7. Lý do là agent dùng `async` (`asyncio.sleep` mô phỏng chờ LLM), nên trong lúc chờ I/O, một tiến trình vẫn xử lý song song được nhiều request; p50 gần như không đổi (189 → 191 ms).
- **Từ c=10 đến c=50 tăng nhưng kém xa tuyến tính.** Lý thuyết khoảng 210 RPS, đo được 106. Mỗi worker chỉ gửi 6 request (300 / 50), nên **đuôi chậm** chi phối tổng thời gian chạy: chỉ cần một request rơi vào nhóm "slow" (khoảng 1,7 giây) là cả lần test kéo dài thêm 1,7 giây, trong khi cả lần test chỉ mất 2,83 giây. p50 vẫn ổn (196 ms), tức hệ thống chưa bão hoà.
- **c=100 thì RPS giảm** (106 → 74) và **p95 vọt lên 2093 ms**, p50 tăng lên 274 ms. Đây là dấu hiệu **bão hoà**: một tiến trình uvicorn chỉ có một event loop, còn phần việc tốn CPU của mỗi request (parse JSON, Pydantic, ghi log JSON, cập nhật metric) phải chạy tuần tự. Thêm vào đó, client load test chạy **trên cùng máy** và tranh CPU với agent. Request phải xếp hàng, nên latency tăng mà throughput không tăng.
- **Kết luận:** với cấu hình 1 tiến trình, "điểm gãy" nằm trong khoảng c=50 đến c=100. Muốn chịu c=100 mà vẫn đạt p95 dưới 500 ms thì cần thêm worker hoặc instance, nghĩa là scale ngang (xem mục 5).

### 2.2 Tail latency

Lệnh: bật lại v2 với `MOCK_SLOW_RATE=<x>`, rồi chạy `python load_test.py --url http://localhost:8002 --requests 300 --concurrency 20 --out reports/load_v2_slow_<x>.json`

| `MOCK_SLOW_RATE` | avg (ms) | p95 (ms) | p99 (ms) |
|---|---|---|---|
| 0 | 190.4 | 218.7 | 225.2 |
| 0.03 (mặc định) | 232.0 | 218.1 | 1706.2 |
| 0.1 | 341.3 | 1692.0 | 1718.5 |

(Nguồn: `reports/load_v2_slow_0.json`, `load_v2_slow_0.03.json`, `load_v2_slow_0.1.json`. Thông tin thêm: RPS lần lượt 101.63, 62.08, 48.08; error rate 3.00%, 0.67%, 1.00%. Lần chạy `slow_0` có 9/300 lỗi 503, chỉ là ngẫu nhiên của `MOCK_ERROR_RATE`, không liên quan tới latency.)

**Nhận xét: chỉ số nào nhạy nhất với request chậm? Vì sao SLO không nên đặt theo average?**

- **p99 nhạy nhất.** Chỉ cần 3% request chậm là p99 nhảy từ 225 lên 1706 ms (**tăng 7,6 lần**), trong khi **avg chỉ tăng 22%** (190 → 232 ms) và **p95 gần như không đổi** (218,7 → 218,1 ms). Lý do: 3% request chậm nằm "ngoài" ngưỡng 95% nhưng "trong" ngưỡng 99%.
- Khi tỉ lệ chậm lên **10%**, tức vượt quá 5% đuôi, thì **p95 cũng vọt lên 1692 ms** và SLO p95 bắt đầu FAIL. Lúc này avg mới là 341 ms, **trông vẫn "ổn"** vì vẫn dưới 500 ms.
- **Average che giấu đuôi.** 10% người dùng phải chờ khoảng 1,7 giây, mà avg 341 ms vẫn qua được một SLO "avg < 500 ms". Avg là trung bình của cả phần nhanh lẫn phần chậm, nên vài request rất chậm bị "pha loãng". Người dùng không cảm nhận latency trung bình; mỗi người cảm nhận request **của chính họ**. Vì vậy SLO nên đặt theo **percentile** (p95 hoặc p99): "95% request nhanh hơn X ms" là cam kết đo được với từng người dùng.
- Throughput cũng giảm (101 → 62 → 48 RPS) dù agent không bận thêm: vì concurrency cố định ở 20, mỗi "slot" bị giữ lâu hơn bởi request chậm. Theo định luật Little, latency trung bình tăng thì RPS giảm.

---

## 3. Benchmark chất lượng (develop, `eval/run_eval.py`)

Lệnh:
```bash
python eval/run_eval.py --url http://localhost:8001 --out reports/eval_v1.json
python eval/run_eval.py --url http://localhost:8002 --out reports/eval_v2.json --baseline reports/eval_v1.json
# sửa KNOWLEDGE_BASE, tắt rồi bật lại v2
python eval/run_eval.py --url http://localhost:8002 --min-accuracy 1.0 --baseline reports/eval_v2.json --out reports/eval_v2_fixed.json
```

| Chỉ số | Agent v1 | Agent v2 | Agent v2 (sau khi sửa KB) |
|---|---|---|---|
| Accuracy | 4.35% (1/23) | 91.3% (21/23) | **100% (23/23)** |
| Avg tokens / câu | 57.3 | 109.0 | 114.3 |
| Tổng cost (USD) | 0.000407 | 0.000760 | 0.000796 |
| Cost / câu đúng (USD) | 0.00040695 | 0.00003619 | 0.00003461 |
| Quality gate | ❌ FAIL (cần ≥ 80%) | ✅ PASS (≥ 80%, 0 regression so với v1) | ✅ PASS (≥ 100%, 0 regression so với v2) |

(Nguồn: `reports/eval_v1.json`, `eval_v2.json`, `eval_v2_fixed.json`.)

**Những câu v2 trả lời sai ban đầu và cách bạn sửa:**

| ID | Keyword bị thiếu | Bạn đã sửa gì |
|---|---|---|
| `security-02` ("JWT khác gì API key trong xác thực?") | `token`, `hết hạn`, `chữ ký` | Thêm tài liệu kích hoạt bằng từ khoá `["jwt"]` vào `KNOWLEDGE_BASE`: *"API key là chuỗi bí mật cố định, không tự hết hạn. JWT là token có chữ ký số (HMAC/RSA), chứa thông tin user, role và thời điểm hết hạn (exp); server xác minh chữ ký mà không cần tra database."* |
| `scaling-03` ("Kubernetes HPA scale dựa trên những chỉ số nào?") | `cpu`, `memory`, `custom metrics` | Thêm tài liệu kích hoạt bằng `["hpa", "kubernetes", "autoscal"]`: *"Kubernetes HPA (Horizontal Pod Autoscaler) tự tăng giảm số pod dựa trên CPU, memory hoặc custom metrics như RPS hay độ dài hàng đợi."* |

Trước khi thêm, mình **kiểm tra va chạm từ khoá** trên cả 23 câu của golden dataset: `jwt` chỉ khớp `security-02`, còn `hpa` và `kubernetes` chỉ khớp `scaling-03`. Vì vậy tài liệu mới không thể "chiếm chỗ" tài liệu đúng của câu khác (retrieval lấy top-1 theo số từ khoá khớp). Kết quả: **2 câu được cải thiện, 0 regression**. Phần sửa được chép sang cả `develop/utils/mock_llm.py` và `production/utils/mock_llm.py`, để stack Docker ở Part 7 Bước 2 cũng đạt 100%.

> Ghi chú: p95 của eval `v2_fixed` là 1530,7 ms (so với 211,5 ms ở `eval_v2`). Đây là nhiễu mẫu nhỏ: eval chỉ có 23 request, nên một request rơi vào nhóm "slow" (3%) đã đủ thành p95. KB mới không làm agent chậm hơn; số token chỉ tăng 5,3 mỗi câu.

**Job CI chặn merge:** [`.github/workflows/eval.yml`](.github/workflows/eval.yml). Ở mỗi pull request chạm vào `06-lab-complete/benchmark-observability/**`, job sẽ:
1. Cài dependency.
2. Bật agent v2 với `MOCK_ERROR_RATE=0`, để lỗi ngẫu nhiên không làm job fail oan.
3. Chạy `run_eval.py --min-accuracy 0.85 --baseline reports/eval_v2_fixed.json`.

`run_eval.py` **trả exit code 1** khi accuracy thấp hơn ngưỡng **hoặc** có câu bị regression so với baseline. Exit code khác 0 làm step fail, kéo theo job fail và check `quality-gate` trên PR chuyển đỏ. Bật branch protection "Require status checks to pass" cho `main` thì PR **không merge được** cho tới khi sửa xong. Report JSON được upload làm artifact để xem câu nào sai.

**Nhận xét về trade-off chất lượng / chi phí / latency giữa v1 và v2:**

- **Chất lượng:** v2 có bước retrieval (RAG) nên accuracy tăng từ 4,35% lên 91,3%, rồi 100% sau khi bổ sung KB. v1 chỉ đúng câu "Deploy nghĩa là gì?" nhờ câu trả lời cài sẵn.
- **Chi phí mỗi câu:** v2 **đắt hơn** khoảng 1,9 lần, từ 57,3 lên 109,0 token mỗi câu, vì tài liệu tìm được bị nhồi vào prompt. Tổng cost tăng từ $0.000407 lên $0.000760.
- **Latency:** v2 **chậm hơn** khoảng 36 ms ở p95 (175,3 → 211,5 ms), do mất thêm khoảng 20 ms retrieval và prompt dài hơn (`input_tokens × 0.2 ms`).
- **Nhưng cost / câu đúng của v2 rẻ hơn khoảng 11 lần** ($0.000407 so với $0.0000362). Một câu trả lời sai là chi phí bị **lãng phí**: người dùng phải hỏi lại, hoặc tệ hơn là làm theo thông tin sai. Vì vậy so hai phiên bản theo "cost / câu" sẽ kết luận sai rằng v1 rẻ hơn; **"cost / câu đúng"** mới phản ánh giá trị nhận được trên mỗi đồng chi ra.
- **Kết luận:** chọn v2. Phần latency tăng thêm (+36 ms p95) vẫn nằm xa dưới SLO 500 ms.

---

## 4. Observability stack (production)

Stack: `06-lab-complete/benchmark-observability/production/`, bật bằng `docker compose -p k5-day14-observability up -d --build` (agent ×2, Nginx, Prometheus v3.16, Grafana 13.2, Jaeger 2.23, Locust 2.47). Tải nền trong suốt các thí nghiệm là Locust headless **30 user, ramp 5** (`docker compose -p k5-day14-observability run -d --rm --no-deps locust ... --headless -u 30 -r 5`). Thời gian tới lúc firing đo bằng một script poll `GET /api/v1/alerts` của Prometheus mỗi 2 giây, tính từ lúc chạy lệnh đổi cấu hình.

**Hai lỗi gặp phải và đã xử lý trước khi đo:**
1. **Dockerfile mẫu của agent không chạy được** (`ModuleNotFoundError: No module named 'uvicorn'`, container restart liên tục, Nginx trả 504). Nguyên nhân: package được cài `--user` rồi copy vào `/home/agent/.local`, nhưng user `agent` lại có home là `/app` (`useradd -d /app`), nên Python tìm ở `/app/.local`. Sửa bằng cách thêm `ENV PYTHONUSERBASE=/home/agent/.local` vào `production/Dockerfile`.
2. **`docker compose run locust` tự scale agent về `replicas: 2`.** Lệnh `run` khởi động lại các service phụ thuộc (locust → nginx → agent) theo `deploy.replicas: 2` trong compose file, nên lần đo đầu của `scale_1` thực chất có 2 instance và `scale_3` bị giảm còn 2 giữa chừng (Prometheus cho thấy target thứ 3 chỉ `up` trong 15 giây). Số liệu lần đó bị **loại bỏ**. Các lần đo trong báo cáo đều chạy với **`--no-deps`**, và mình xác nhận bằng `count(up{job="agent"}==1)` trong suốt thời gian chạy (xem mục 5).

### 4.0 Trả lời Exercise 7.4 (trạng thái bình thường, 30 user, 2 instance, đo lúc 09:26:30 UTC)

| PromQL (cửa sổ 1 phút) | Giá trị |
|---|---|
| avg `/ask` = `rate(..._sum) / rate(..._count)` | **236 ms** |
| p50 / **p95** / p99 `/ask` | 171 ms / **293 ms** / 1848 ms |
| req/s theo instance | `172.20.0.6` = 9.16 · `172.20.0.8` = 8.75 |
| tokens/s | input = **1380** · output = **726** |
| cost | $3.93/giờ |

1. **p95 khoảng 293 ms, avg khoảng 236 ms.** Hai số khá gần nhau vì đa số request nằm quanh 170–220 ms. Khoảng cách thật sự nằm ở **p99 = 1848 ms**, tức **tail latency**: khoảng 3% request rơi vào nhánh "slow" (+1,5 giây) của mock LLM. Avg chỉ bị kéo lên một chút (khoảng 60 ms so với p50), nên nhìn avg không thể biết có 1/33 người dùng phải chờ gần 2 giây.
2. **Nginx chia gần đều:** 9.16 so với 8.75 req/s (lệch khoảng 4,5%). Lần chạy 3 instance ở mục 5 còn đều hơn: 19.6 / 19.8 / 19.8 req/s. Chênh lệch nhỏ là do round-robin kèm `keepalive`, và vì Locust tạo request ngẫu nhiên.
3. **Input tokens/s gần gấp đôi output tokens/s** (1380 so với 726). Prompt gửi vào LLM gồm system prompt, **tài liệu retrieval (RAG)** và câu hỏi, còn output chỉ là câu trả lời ngắn. Bằng chứng: chuyển sang v1 (không retrieval) ở thí nghiệm E thì input giảm từ 1368 xuống 664 tokens/s. Vì input chiếm phần lớn token, tối ưu RAG (top-k, cắt tài liệu) sẽ giảm chi phí nhiều nhất.
4. **`curl http://localhost:8080/metrics` trả `404`.** `nginx.conf` có `location = /metrics { return 404; }`. Metric chứa thông tin nội bộ (route, lưu lượng, số instance, chi phí) nên không public ra ngoài. Prometheus vẫn scrape được vì nó gọi **trực tiếp từng container** `agent:8000/metrics` trong mạng nội bộ `obs_net` (DNS service discovery), không đi qua Nginx.

### 4.1 Screenshot

- [x] Dashboard Grafana khi đang có tải (thấy rõ Golden Signals): [`screenshots/grafana-dashboard.png`](screenshots/grafana-dashboard.png). Last 15 minutes, Locust 30 user, trạng thái A + D: Error rate 19.78% (đỏ), Instances up 1, p95 294.72 ms, LLM cost (1h) $4.25 (đỏ)
- [x] Một trace chậm trong Jaeger (thấy span nào chiếm thời gian): [`screenshots/jaeger-slow-trace.png`](screenshots/jaeger-slow-trace.png). Trace `40cc57bc5d7e667cba530aa433dae47d`, 1.7 s, span `chat mock-llm-small` chiếm gần toàn bộ, tokens input 81 / output 46
- [x] Một trace lỗi trong Jaeger (có event `exception`): [`screenshots/jaeger-error-trace.png`](screenshots/jaeger-error-trace.png). Trace `bfa137ea4c02d128c8a11621b1a9a041`, `POST /ask` 503, span `chat mock-llm-small` có `error.type=upstream_unavailable` và event `exception` (`utils.mock_llm.LLMError: Upstream LLM error: 503 Service Unavailable (mock)`, kèm stacktrace)
- [x] Trang Alerts của Prometheus với ít nhất 2 alert đang **firing**: [`screenshots/prometheus-alert-firing.png`](screenshots/prometheus-alert-firing.png). Nhóm `agent-slo` FIRING (2): **`AgentHighErrorRate`** (value 0.2069) và **`AgentInstanceDown`** (`instance="172.20.0.6:8000"`), khi bật đồng thời A (`MOCK_ERROR_RATE=0.2`) và D (`docker pause` agent-1)

(4 ảnh được chụp từ stack đang chạy bằng Chrome headless điều khiển qua Playwright: mở đúng URL Grafana/Jaeger/Prometheus trên `localhost`, bấm mở span và event cần xem, rồi chụp toàn trang.)

Alert rules đã được unit test: `docker run --rm -v "$PWD/prometheus:/p" --entrypoint promtool prom/prometheus:v3.16.0 test rules /p/alert_rules_test.yml` cho kết quả `SUCCESS`.

### 4.2 Thí nghiệm "phá hệ thống"

Mỗi thí nghiệm đổi cấu hình bằng biến môi trường khi chạy `docker compose -p k5-day14-observability up -d --scale agent=2 agent` (ví dụ `MOCK_ERROR_RATE=0.2 docker compose ... up -d ...`), xong thì trả về mặc định.

| # | Thay đổi | Alert nào firing | Thời gian từ lúc đổi → firing | Panel nào phản ánh rõ nhất |
|---|---|---|---|---|
| A | `MOCK_ERROR_RATE=0.2` | `AgentHighErrorRate` (error rate đo được **21,7%**, value lúc firing 0.208) | **85 s** (pending ở +26 s, `for: 1m`). Lần lặp lại lúc dựng trạng thái chụp ảnh: 77 s và 75 s | 🚦 **Error rate** đổi sang đỏ (1% → 21,7%); 🤖 LLM calls ok/error; Jaeger có trace `error=true` |
| B | `MOCK_SLOW_RATE=0.3` | `AgentHighLatencyP95` (p95 từ 291 lên **1917 ms**) | **145 s** (pending ở +20 s, `for: 2m`) | ⏱️ **Latency p50/p95/p99**: p95 và p99 vọt lên khoảng 1,9 giây, p50 và avg tăng ít hơn. Traffic giảm từ 17,8 xuống 11,4 req/s vì user chờ lâu hơn |
| C | `LLM_MODEL=mock-llm-large` (áp lên trạng thái B; chỉ đổi biến này) | `LLMCostBurnRateHigh` (từ $1.68/h lên **$26.42/h**) | **147 s** (pending ở +26 s, `for: 2m`; cửa sổ `rate(...[5m])` làm tốc độ đốt tiền tăng dần) | 🤖 **Cost USD/giờ**: cost mỗi request tăng từ $0.0000359 lên **$0.000601 (16,7 lần)**; LLM p50 từ 152 lên **440 ms (2,9 lần)** |
| D | `docker pause k5-day14-observability-agent-1` | `AgentInstanceDown` (`up{instance="172.20.0.6:8000"} == 0`) | **34 s** (pending ở +8 s, `for: 30s`). Lần lặp lại: 44 s và 42 s | 🚦 **Instances up** từ 2/2 xuống 1/2. Nginx ghi **30 lỗi 504** trong 2 phút (`upstream timed out`, Locust max 10004 ms = `proxy_read_timeout 10s`), nhưng panel **Error rate của agent vẫn xanh (1,06%)** và metric agent ghi **0 request 504** |
| E | `AGENT_VERSION=v1` | **Không có** (theo dõi 180 s; 3 alert SLO đều inactive) | — | 🤖 **Retrieval hit ratio** mất hẳn (17,4 hit/s, series biến mất); 🤖 **tokens/s** giảm khoảng một nửa (input 1368 → 664, output 718 → 360); 🧩 **bảng version** đổi v2 → v1. Các golden signal còn **"đẹp hơn"**: p95 298 → 198 ms, cost giảm |

**Quan sát thêm:**
- **`LLMCostBurnRateHigh` firing ngay ở trạng thái bình thường** (model nhỏ, 30 user, khoảng 17 req/s): $3.8–4.3/giờ, vượt ngưỡng $2/giờ. Ngưỡng này được đặt quá thấp so với chính mức tải mà bài lab yêu cầu, nên trở thành **alert giả (false positive) thường trực**, và người trực sẽ dần bỏ qua nó (alert fatigue). Cost alert nên đặt theo **budget thật** (ví dụ `DAILY_BUDGET_USD / 24`) hoặc theo **cost mỗi request** so với baseline (thí nghiệm C làm cost mỗi request tăng 16,7 lần, đó mới là tín hiệu bất thường), thay vì tổng $/giờ phụ thuộc vào traffic.
- Ngay sau mỗi lần `up -d` tạo lại container, `AgentInstanceDown` vào **pending vài giây** rồi tự hết: target IP cũ vẫn còn trong DNS SD tới 10 giây. Nhờ `for: 30s`, alert không firing oan. Đây là ví dụ cho thấy vì sao cần `for`.

**Thí nghiệm E không làm alert nào firing. Bạn sẽ phát hiện loại sự cố này trong production bằng cách nào?**

Đây là **sự cố chất lượng**, không phải sự cố hạ tầng. Agent vẫn trả 200 nhanh và rẻ, chỉ là trả lời **sai**. Metric hạ tầng (latency, lỗi, uptime) không đo "đúng/sai", nên cần:
1. **Quality gate trước khi deploy:** chạy `eval/run_eval.py` trên golden dataset trong CI (`.github/workflows/eval.yml`). Bản v1 có accuracy 4,35%, thấp hơn ngưỡng 85%, nên job fail và **không deploy được ngay từ đầu**.
2. **Eval liên tục trên production:** một job định kỳ (synthetic probe) gửi golden questions vào URL thật, xuất metric `agent_eval_accuracy` cho Prometheus và đặt alert, ví dụ `agent_eval_accuracy < 0.85 for 10m`.
3. **Alert dựa trên metric "proxy" của chất lượng:** `sum(rate(agent_retrieval_total{result="hit"}[5m])) / sum(rate(http_requests_total{route="/ask"}[5m])) < 0.5` (hit ratio từ 100% về 0 khi đổi sang v1), hoặc alert khi `agent_info{version!="<bản kỳ vọng>"}` (phát hiện deploy nhầm bản).
4. **Tín hiệu từ người dùng:** nút 👍/👎, tỉ lệ người dùng hỏi lại cùng câu, và LLM-as-judge chấm mẫu ngẫu nhiên khoảng 1% traffic.

### 4.3 Debug bằng trace

Trace chậm nhất có span khớp với log (lấy trong lúc chạy thí nghiệm B, qua Jaeger API v3 `GET /api/v3/traces`, Service `observable-agent`):

- `trace_id`: **`40cc57bc5d7e667cba530aa433dae47d`**
- Tổng thời gian: **1720.5 ms** (span `POST /ask`)
- Span chiếm nhiều thời gian nhất: **`chat mock-llm-small`** (**1693.5 ms, 98,4%**). Các span còn lại: `agent.run` 1719.0 ms (span cha), `agent.retrieve_context` 25.3 ms (1,5%). Attributes: `gen_ai.request.model=mock-llm-small`, `gen_ai.usage.input_tokens=81`, `gen_ai.usage.output_tokens=46`. Kết luận: **chậm do LLM upstream** (nhánh tail latency +1,5 giây), không phải do code agent hay retrieval.
- Dòng log tương ứng (`docker compose -p k5-day14-observability logs agent | grep 40cc57bc5d7e667cba530aa433dae47d`):

```json
{"ts": "2026-11-26T09:30:59.032192+00:00", "level": "INFO", "service": "observable-agent", "instance": "df0bd841f614", "event": "llm_call", "trace_id": "40cc57bc5d7e667cba530aa433dae47d", "span_id": "2691c5212259347f", "request_id": "b356637098a8", "model": "mock-llm-small", "agent_version": "v2", "input_tokens": 81, "output_tokens": 46, "cost_usd": 4e-05, "llm_ms": 1694.0}
{"ts": "2026-11-26T09:30:59.032489+00:00", "level": "INFO", "service": "observable-agent", "instance": "df0bd841f614", "event": "http_request", "trace_id": "40cc57bc5d7e667cba530aa433dae47d", "span_id": "2691c5212259347f", "request_id": "b356637098a8", "method": "POST", "route": "/ask", "status": 200, "ms": 1720.1}
```

**Trace lỗi** (trong thí nghiệm A): `bfa137ea4c02d128c8a11621b1a9a041`, tổng 114.6 ms. Span `POST /ask`, `agent.run` và `chat mock-llm-small` đều có `status=ERROR`, và span `chat mock-llm-small` (92.6 ms) có **event `exception`**: `utils.mock_llm.LLMError: Upstream LLM error: 503 Service Unavailable (mock)`. Log khớp:

```json
{"ts": "2026-11-26T09:27:44.757834+00:00", "level": "INFO", "service": "observable-agent", "instance": "d187e4ea01b7", "event": "llm_error", "trace_id": "bfa137ea4c02d128c8a11621b1a9a041", "span_id": "808a891851e49b12", "request_id": "9c6d726e7ecf", "error": "Upstream LLM error: 503 Service Unavailable (mock)"}
```

> **Phát hiện khi đối chiếu trace với log:** sắp theo thời lượng span thì trace "chậm nhất" là `0cf835dad05279442ab93db80c07da07` với **4334.3 ms**, nhưng log của chính request đó ghi `"ms": 1718.0`. Mình so span với log của toàn bộ **989 trace**: độ lệch trung vị chỉ 0,5 ms, nhưng **12 trace lệch đúng +2616.3 ms**. Lệch đều một hằng số chứng tỏ **đồng hồ hệ thống của VM Docker Desktop bị nhảy khoảng 2,6 giây** đúng lúc 12 request đó đang chạy. OpenTelemetry đặt thời gian span bằng đồng hồ thật (`time_ns`), nên bị kéo dài theo; middleware log đo bằng `perf_counter` (đồng hồ đơn điệu), nên không bị ảnh hưởng. Bài học: **đừng tin một span đơn lẻ**, hãy đối chiếu bằng `trace_id` với log hoặc metric trước khi kết luận. Vì vậy trace dùng để phân tích ở trên là trace chậm nhất **có span khớp với log**.

---

## 5. Benchmark scaling (production, Locust headless, 100 users, 2 phút)

Lệnh (chạy với `--no-deps` để `compose run` không reset số replica, xem phần đầu mục 4):

```bash
docker compose -p k5-day14-observability up -d --scale agent=1 agent
docker compose -p k5-day14-observability run --rm --no-deps locust -f /mnt/locust/locustfile.py --host http://nginx \
  --headless -u 100 -r 10 -t 2m --csv /mnt/results/scale_1
docker compose -p k5-day14-observability up -d --scale agent=3 agent
docker compose -p k5-day14-observability run --rm --no-deps locust -f /mnt/locust/locustfile.py --host http://nginx \
  --headless -u 100 -r 10 -t 2m --csv /mnt/results/scale_3
```

Số instance được Prometheus xác nhận trong suốt lần chạy (`count(up{job="agent"}==1)`): `scale_1` luôn = **1**, `scale_3` luôn = **3** (req/s mỗi instance: 19.6 / 19.8 / 19.8).

| Số instance | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Failures |
|---|---|---|---|---|---|
| 1 | 55.96 | 190 | 270 | 1700 | 67 / 7181 (0.93%) |
| 3 | 56.78 | 190 | 220 | 1700 | 70 / 7111 (0.98%) |

(Hàng `POST /ask` trong `benchmark-results/scale_1_stats.csv` và `scale_3_stats.csv`. Hàng Aggregated, gồm cả `/health`: 61.60 so với 62.90 RPS; p95 250 so với 220 ms. Failures đều là 503 do mock LLM lỗi khoảng 1%.)

**Giải thích kết quả: scale có cải thiện p95 không? Nút thắt nằm ở đâu?**

- **p95 cải thiện nhẹ** (270 → 220 ms, giảm 19%), còn **RPS gần như không đổi** (56,0 → 56,8, tăng 1,5%). **p50 và p99 không đổi.**
- **RPS không tăng vì nút thắt là bộ tạo tải, không phải agent.** Locust là hệ "đóng" (closed loop): 100 user, mỗi user gửi request, chờ trả lời, **nghỉ 0,5–2 giây** (`wait_time = between(0.5, 2)`, trung bình 1,25 giây) rồi mới gửi tiếp. Thông lượng tối đa xấp xỉ 100 ÷ (1,25 + 0,23) ≈ **67 req/s** cho mọi endpoint, tức khoảng 61 req/s cho `/ask`, và con số đo được (56 + 5,6) chạm đúng trần này. Thêm instance không làm user gửi nhanh hơn.
- **Agent 1 instance chưa bão hoà:** CPU **0,20 core** trên giới hạn 0,5 core, khoảng 18 request đang xử lý (in-flight). Agent dùng `async` và LLM là I/O (`asyncio.sleep`), nên một instance chờ song song được nhiều request.
- **Vì sao p95 vẫn giảm một chút:** với 1 instance bị giới hạn 0,5 CPU, phần việc CPU của mỗi request (Pydantic, JSON, OpenTelemetry export, metric) thỉnh thoảng phải xếp hàng, nên p95 = 270 ms. Chia cho 3 instance thì hàng đợi đó biến mất, p95 = 220 ms, sát với **latency của chính LLM** (LLM p95 khoảng 198 ms) cộng retrieval 20 ms.
- **p99 = 1700 ms ở cả hai** là **tail latency của LLM upstream** (3% request +1,5 giây). Scale ngang không sửa được độ trễ của nhà cung cấp LLM. Muốn giảm p99 phải xử lý ở tầng LLM: timeout cộng retry hoặc hedged request, cache câu trả lời, dùng model nhanh hơn hoặc streaming.
- **Kết luận:** ở 100 user, agent còn dư sức, **nút thắt là latency của LLM** (sàn của p50/p95/p99) **và think-time của người dùng**. Muốn thấy lợi ích của scale ngang thì phải tăng tải tới mức 1 instance bão hoà CPU (ví dụ 300+ user hoặc giảm `wait_time`); khi đó RPS của 1 instance sẽ chững lại còn 3 instance tiếp tục tăng.

---

## 6. Kết luận

- **3 điều học được về benchmark & observability:**
  1. **Average nói dối, percentile mới nói thật.** Trong thí nghiệm `MOCK_SLOW_RATE` (mục 2.2), 3% request chậm làm p99 tăng 7,6 lần mà avg chỉ tăng 22%. Ở 10% thì avg 341 ms vẫn "đạt" một SLO theo avg, trong khi 10% người dùng phải chờ 1,7 giây. SLO phải đặt theo p95/p99, và dashboard phải vẽ p99 cạnh avg.
  2. **Metric chỉ thấy những gì service đó tự thấy, nên cần nhiều lớp quan sát.** Lúc pause instance, Nginx trả 30 lỗi 504 mà panel error rate của agent vẫn xanh. Lúc đổi sang v1, chất lượng sụp từ 100% xuống 4% mà mọi golden signal đều đẹp hơn. Cần giám sát ở cả tầng load balancer, synthetic check từ bên ngoài, và **eval chất lượng** như một tín hiệu riêng.
  3. **Phải kiểm chứng chính công cụ đo.** Hai lần số liệu sai trong lab này đến từ công cụ chứ không phải từ agent: `docker compose run` lặng lẽ đổi số replica (làm sai benchmark scaling), và đồng hồ VM nhảy làm 12 span dài thêm 2,6 giây. Cả hai chỉ bị phát hiện nhờ **đối chiếu chéo** (`count(up)` trong Prometheus; `trace_id` giữa Jaeger và log). Một con số đẹp mà không kiểm chứng thì chưa nên tin.
- **Nếu đưa agent này lên production thật, sẽ thêm metric / alert gì?**
  - **Alert theo error budget burn rate** (multi-window: 5 phút và 1 giờ) thay cho ngưỡng error rate cố định, để vừa bắt sự cố nhanh vừa không báo động giả.
  - **Cost alert theo budget và theo cost mỗi request** (`rate(llm_cost_usd_total) / rate(llm_requests_total)` vượt 2 lần baseline) thay cho $2/giờ cố định, vì ngưỡng hiện tại firing ngay cả lúc bình thường.
  - **Chất lượng:** `agent_eval_accuracy` từ eval định kỳ trên production; retrieval hit ratio thấp hơn 50%; alert khi `agent_info{version}` khác bản kỳ vọng.
  - **Tầng ngoài:** metric và alert ở Nginx/LB (tỉ lệ 5xx/504, upstream response time) cùng synthetic probe từ bên ngoài gọi `/ask` thật.
  - **Saturation:** CPU/memory so với limit của container, độ dài hàng đợi (`agent_in_flight_requests` so với concurrency), và token-per-minute còn lại so với quota của nhà cung cấp LLM.
  - **Tracing:** tail-based sampling (giữ 100% trace lỗi và chậm, khoảng 5% trace bình thường) để giảm chi phí; và chạy NTP/chrony trên host để tránh lệch đồng hồ như đã thấy.
