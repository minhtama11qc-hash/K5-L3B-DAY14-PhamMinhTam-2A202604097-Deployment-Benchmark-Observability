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

> Phần này làm ở CP8 (Part 7 Bước 2, sau giờ lab), trên stack `docker compose -p k5-day14-observability`.

### 4.1 Screenshot

- [ ] Dashboard Grafana khi đang có tải (thấy rõ Golden Signals): `screenshots/grafana-dashboard.png`
- [ ] Một trace chậm trong Jaeger (thấy span nào chiếm thời gian): `screenshots/jaeger-slow-trace.png`
- [ ] Một trace lỗi trong Jaeger (có event `exception`): `screenshots/jaeger-error-trace.png`
- [ ] Trang Alerts của Prometheus với ít nhất 2 alert đang **firing**: `screenshots/prometheus-alert-firing.png`

### 4.2 Thí nghiệm "phá hệ thống"

| # | Thay đổi | Alert nào firing | Thời gian từ lúc đổi → firing | Panel nào phản ánh rõ nhất |
|---|---|---|---|---|
| A | `MOCK_ERROR_RATE=0.2` | | | |
| B | `MOCK_SLOW_RATE=0.3` | | | |
| C | `LLM_MODEL=mock-llm-large` | | | |
| D | `docker pause` 1 instance | | | |
| E | `AGENT_VERSION=v1` | | | |

**Thí nghiệm E không làm alert nào firing. Bạn sẽ phát hiện loại sự cố này trong production bằng cách nào?**

...

### 4.3 Debug bằng trace

Chọn 1 trace chậm nhất bạn tìm được:

- `trace_id`: ...
- Tổng thời gian: ... ms
- Span chiếm nhiều thời gian nhất: ... (... ms, ...%)
- Dòng log tương ứng (grep theo `trace_id`):

```json

```

---

## 5. Benchmark scaling (production, Locust headless, 100 users, 2 phút)

| Số instance | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Failures |
|---|---|---|---|---|---|
| 1 | | | | | |
| 3 | | | | | |

**Giải thích kết quả:** Scale có cải thiện p95 không? Nút thắt nằm ở đâu?

...

---

## 6. Kết luận

- 3 điều bạn học được về benchmark & observability:
  1. ...
  2. ...
  3. ...
- Nếu đưa agent này lên production thật, bạn sẽ thêm metric / alert nào nữa?

...
