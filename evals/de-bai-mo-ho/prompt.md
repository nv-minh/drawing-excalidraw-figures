---
tags: [skill-creator]
max_turns: 40
timeout_seconds: 900
allowed_tools: [Read, Glob, Grep, Skill, Write, Edit, Bash]
---

Vẽ giúp mình sơ đồ phần thanh toán để đưa vào tài liệu nhé, vẽ bằng Excalidraw cho đẹp. Mình chỉ có mấy dòng này. Lưu spec và các file xuất ra vào thư mục hinh-ve/ ở thư mục làm việc. Mình đi họp, không trả lời tin nhắn được trong lúc bạn làm.

<note>
app gọi API thanh toán, API gọi sang cổng thanh toán bên ngoài. cổng hay timeout nên có thử lại vài lần. xong thì bắn sự kiện vào hàng đợi, bên gửi hoá đơn và bên kế toán cùng nghe. cuối ngày có job đối soát với cổng, lệch thì báo người trực.
</note>
