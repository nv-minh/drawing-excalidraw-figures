---
tags: [skill-creator]
max_turns: 40
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

Đoạn mô tả kiến trúc hệ thống xử lý đơn hàng dưới đây đang toàn chữ. Hãy vẽ giúp tôi một hình Excalidraw (nhãn tiếng Việt) cho một backend developer mới vào team nhìn phát nhận ra ngay từng loại thành phần (edge/LB, API, cache, database, message queue/stream, object storage, observability) và luồng đồng bộ vs bất đồng bộ. Đặt tên spec là `order-pipeline.json`, lưu spec và các file xuất ra vào thư mục `hinh-ve/` ở thư mục làm việc.

<bai>
## Kiến trúc xử lý đơn hàng (Order Pipeline)

Hệ thống nhận trung bình 1.200 request/giây từ trình duyệt web của khách hàng:

1. **Tầng biên (Edge & Routing):** Mọi request đi qua **Nginx Load Balancer** để chia tải đều xuống cụm **Order API (3 replica)**.
2. **Đọc sản phẩm & giỏ hàng (Read path):** Order API hỏi **Redis Cache** trước (TTL 60 giây). Khoảng **85%** lượt đọc trúng cache (~1 ms) và trả về ngay; chỉ **15%** trượt cache mới đọc xuống **PostgreSQL** (`orders`, ~18 ms).
3. **Đặt đơn hàng (Write path — đồng bộ):** Khi khách bấm `POST /orders`, Order API ghi thẳng một dòng trạng thái `PENDING` vào **PostgreSQL** rồi trả ngay `202 Accepted` cho khách (không chờ gửi mail hay xuất hoá đơn).
4. **Xử lý hậu kỳ (Async pipeline — bất đồng bộ):** Song song với việc trả `202`, Order API bắn sự kiện `orders.created` vào **Kafka** (6 partition). Hai nhóm consumer độc lập đọc từ topic này:
   - **Invoice Worker** tạo PDF hoá đơn và lưu lên **AWS S3** (`invoices/2026/*.pdf`).
   - **Notification Worker** đẩy job sang hàng đợi **RabbitMQ** để gửi email xác nhận cho khách.
5. **Giám sát (Observability):** Order API và các worker đẩy metric p99 latency và consumer lag về **Prometheus** để cảnh báo khi lag vượt 1.000 message.
</bai>
