# drawing-excalidraw-figures

[English](README.md) · **Tiếng Việt**

Đưa vài dòng ghi chú hay một đoạn văn kỹ thuật, nhận về hình Excalidraw vẽ tay: kéo vào excalidraw.com sửa tiếp được, đúng màu ở cả chế độ sáng và tối.

<table>
<tr>
<td width="50%" valign="top"><a href="docs/images/reference/hatch-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/hatch-dark.png"><img src="docs/images/reference/hatch-light.png" alt="Backend gọi xe: vùng gạch chéo, ô gạch đan với icon cùng màu" width="430"></picture></a><br><b><code>hatch</code></b> - vùng gạch chéo, icon cùng màu với ô - <a href="examples/56-ride-hailing-hatched.json">spec</a></td>
<td width="50%" valign="top"><a href="docs/images/reference/colorful-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/colorful-dark.png"><img src="docs/images/reference/colorful-light.png" alt="Nền tảng AI trên Amazon EKS: khối pastel tô theo vai trò, có chú thích" width="430"></picture></a><br><b><code>colorful</code></b> - khối pastel, mỗi vai trò một màu - <a href="examples/57-eks-ai-platform-colorful.json">spec</a></td>
</tr>
</table>

Xem thêm: [cài đặt](#cài-đặt), [spec trong 30 giây](#spec-trong-30-giây), [tham chiếu hình ảnh](#tham-chiếu-hình-ảnh), [thử đổi kiểu và bảng màu ngay trên trang](https://drawing-excalidraw-figures.vercel.app/#playground), [bốn model AI vẽ cùng tám đề](https://drawing-excalidraw-figures.vercel.app/#so-sanh).

## Từ ghi chú thành hình

Một agent dùng skill này vẽ hình dưới đây chỉ từ bốn câu ghi chú, trong lúc không có ai trả lời câu hỏi:

> app gọi API thanh toán, API gọi sang cổng thanh toán bên ngoài. cổng hay timeout nên có thử lại vài lần. xong thì bắn sự kiện vào hàng đợi, bên gửi hoá đơn và bên kế toán cùng nghe. cuối ngày có job đối soát với cổng, lệch thì báo người trực.

<p align="center"><a href="docs/images/reference/note-vi-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/note-vi-dark.png"><img src="docs/images/reference/note-vi-light.png" alt="Luồng thanh toán vẽ từ ghi chú: gọi thanh toán, sau khi thanh toán xong, đối soát cuối ngày" width="900"></picture></a></p>

Agent chỉ cần hai lượt vẽ. Nó giữ nguyên "thử lại vài lần" vì ghi chú không cho con số. Tin nhắn gửi kèm hình nói rõ những chỗ agent tự giả định, và liệt kê những điều ghi chú còn bỏ ngỏ, chẳng hạn thử lại có thể trừ tiền khách hai lần không.

## Chọn kiểu vẽ bằng mắt

<p align="center"><img src="docs/images/looks.png" alt="Cùng một hệ thống theo bốn kiểu hatch, colorful, sketch và polished" width="900"></p>

`python3 scripts/ve.py fig.json --looks` ghép cùng một hình theo bốn kiểu vào một ảnh. Khi đề bài chưa rõ, agent hỏi một lượt trước khi vẽ: tối đa ba câu, câu nào cũng kèm gợi ý và một lựa chọn nên dùng.

## 58 template có sẵn

<p align="center"><a href="docs/images/reference/templates-hatch-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/templates-hatch-dark.png"><img src="docs/images/reference/templates-hatch-light.png" alt="Mười hai mẫu có sẵn trong kiểu hatch, kèm tên file" width="900"></picture></a></p>
<p align="center"><a href="docs/images/reference/templates-colorful-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/templates-colorful-dark.png"><img src="docs/images/reference/templates-colorful-light.png" alt="Cũng mười hai mẫu đó trong kiểu colorful" width="900"></picture></a></p>

Mẫu nào trong 58 mẫu ở `examples/` cũng vẽ được theo cả hai kiểu, ví dụ `python3 scripts/ve.py examples/45-aws-serverless-ecommerce.json --style hatch`. Mẫu nào tự đặt bảng màu, bề mặt hoặc màu riêng thì vẫn giữ nguyên các lựa chọn đó.

<table>
<tr>
<td width="50%" valign="top"><a href="examples/40-dag-code-line-anchors.json"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/showcase/40-dag-code-line-anchors-dark.png"><img src="docs/images/showcase/40-dag-code-line-anchors-light.png" alt="Khối code thông minh có lineNumbers, diff, highlight và mũi tên bám thẳng từng dòng" width="380"></picture></a><br><b>khối <code>code</code> neo dòng &amp; diff</b> - <code>lineNumbers</code>, <code>diff</code>, <code>highlight</code> cùng mũi tên bám thẳng vào <code>&lt;id&gt;.line.&lt;N&gt;</code> - <a href="examples/40-dag-code-line-anchors.json">spec</a></td>
<td width="50%" valign="top"><a href="examples/41-distributed-trace-waterfall.json"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/showcase/41-distributed-trace-waterfall-dark.png"><img src="docs/images/showcase/41-distributed-trace-waterfall-light.png" alt="Biểu đồ distributed trace waterfall có span lồng nhau và chú thích lỗi timeout" width="380"></picture></a><br><b>distributed trace waterfall (<code>trace</code>)</b> - cây span OpenTelemetry lồng nhau, tô nổi lỗi timeout và chú thích bám span - <a href="examples/41-distributed-trace-waterfall.json">spec</a></td>
</tr>
<tr>
<td width="50%" valign="top"><a href="examples/42-sankey-conversion-funnel.json"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/showcase/42-sankey-conversion-funnel-dark.png"><img src="docs/images/showcase/42-sankey-conversion-funnel-light.png" alt="Luồng Sankey phân bổ lưu lượng đặt cạnh phễu chuyển đổi nhiều tầng" width="380"></picture></a><br><b>luồng sankey &amp; phễu chuyển đổi (<code>sankey</code> + <code>funnel</code>)</b> - dải luồng tỷ lệ theo lưu lượng đi kèm tỷ lệ <code>%</code> tự tính qua từng tầng - <a href="examples/42-sankey-conversion-funnel.json">spec</a></td>
<td width="50%" valign="top"><a href="examples/43-priority-matrix-wireframe.json"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/showcase/43-priority-matrix-wireframe-dark.png"><img src="docs/images/showcase/43-priority-matrix-wireframe-light.png" alt="Ma trận ưu tiên 2x2 nối sang wireframe giao diện trình duyệt có neo vùng con" width="380"></picture></a><br><b>ma trận 2x2 &amp; wireframe UI (<code>matrix</code> + <code>wireframe</code>)</b> - thẻ ưu tiên nối trực tiếp sang mockup trình duyệt và chú thích neo vùng con - <a href="examples/43-priority-matrix-wireframe.json">spec</a></td>
</tr>
<tr>
<td width="50%" valign="top"><a href="examples/35-dag-microservices-k8s.json"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/showcase/35-dag-microservices-k8s-dark.png"><img src="docs/images/showcase/35-dag-microservices-k8s-light.png" alt="Kiến trúc microservices Auto-DAG trên Kubernetes không cần nhập tọa độ" width="380"></picture></a><br><b>auto-DAG microservices trên K8s (<code>dag-auto</code>)</b> - không cần ghi tọa độ, namespace K8s, deployment nhân bản, Postgres/Kafka/Redis - <a href="examples/35-dag-microservices-k8s.json">spec</a></td>
<td width="50%" valign="top"><a href="examples/36-dag-rag-agent-pipeline.json"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/showcase/36-dag-rag-agent-pipeline-dark.png"><img src="docs/images/showcase/36-dag-rag-agent-pipeline-light.png" alt="Pipeline AI/LLM RAG và tool-calling agent trong vùng GCP VPC" width="380"></picture></a><br><b>pipeline AI/LLM RAG &amp; agent (<code>dag-lr</code> + <code>cloudzone</code>)</b> - guardrail, vector DB, LLM orchestrator, MCP tool server và ranh giới GCP VPC - <a href="examples/36-dag-rag-agent-pipeline.json">spec</a></td>
</tr>
<tr>
<td width="50%" valign="top"><a href="examples/31-cloud-vpc-zones.json"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/examples/31-cloud-vpc-zones-dark.png"><img src="docs/images/examples/31-cloud-vpc-zones-light.png" alt="Vùng Cloud VPC và subnet DMZ tự ôm, ranh giới bảo mật và phễu phóng to callout" width="380"></picture></a><br><b>vùng cloud VPC &amp; phễu callout</b> - khung <code>frame</code>/<code>cloudzone</code> tự ôm subnet, <code>boundary</code> bảo mật và phễu phóng to chi tiết - <a href="examples/31-cloud-vpc-zones.json">spec</a></td>
<td width="50%" valign="top"><a href="examples/32-event-mesh-pipeline.json"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/examples/32-event-mesh-pipeline-dark.png"><img src="docs/images/examples/32-event-mesh-pipeline-light.png" alt="Luồng event mesh với fanout, fanin, pair, double và cầu nhảy đường cắt" width="380"></picture></a><br><b>đường nối thông minh event mesh</b> - <code>fanout</code>, <code>fanin</code>, cặp request/response <code>pair</code>, mũi tên <code>double</code> và cầu nhảy <code>jumps</code> - <a href="examples/32-event-mesh-pipeline.json">spec</a></td>
</tr>
<tr>
<td width="50%" valign="top"><a href="examples/33-sequence-activations.json"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/examples/33-sequence-activations-dark.png"><img src="docs/images/examples/33-sequence-activations-light.png" alt="Biểu đồ sequence với actor theo hình khối kỹ thuật và thanh activation" width="380"></picture></a><br><b>sequence theo vai trò &amp; activation</b> - actor DB/gateway/queue có hình khối riêng kết hợp thanh activation trên lifeline - <a href="examples/33-sequence-activations.json">spec</a></td>
<td width="50%" valign="top"><a href="examples/34-clean-slide-blueprint.json"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/examples/34-clean-slide-blueprint-dark.png"><img src="docs/images/examples/34-clean-slide-blueprint-light.png" alt="Bản thiết kế slide phẳng sắc nét dựng bằng chế độ --style clean" width="380"></picture></a><br><b>phong cách slide phẳng (<code>--style clean</code>)</b> - nét hình học sắc gọn cho thuyết trình (không chỉ nét vẽ tay), bố cục tương đối và swimlane preset - <a href="examples/34-clean-slide-blueprint.json">spec</a></td>
</tr>
</table>

`examples/` chứa **58 template** phủ **102 loại phần tử**: request flow, anatomy, byte cells, timeline, threshold, before/after, two views, ẩn dụ vật lý, failure branch, decision tree, sequence (kể cả `alt`/`opt`/`loop` và `33-sequence-activations`), state machine, ER table, hash ring, code evidence, layer lanes, progressive series, layer stack, curve, icon, swimlane, composite state, ER crow's foot, system two flows, vòng nhân quả, ma trận 2x2, phễu, concept map, flow giải thích từng bước, `31-cloud-vpc-zones` (khung VPC/subnet/DMZ tự ôm, boundary, phễu callout), `32-event-mesh-pipeline` (`fanout`/`fanin`/`pair`/`double`/cầu nhảy), `34-clean-slide-blueprint` (bố cục slide `clean`, định vị tương đối, swimlane có preset), `35`–`44` (tự bố trí cho cloud, RAG, C4, saga, GitOps; neo dòng `code`, `trace`, `sankey`, `matrix`, `wireframe`), `45`–`50` (AWS, GCP, Azure, đa đám mây, chồng tầng isometric, bảng tra hình khối), `51`–`55` (thẻ có số đo, agentic RAG, gói tin và B+Tree, VPC isometric, bento và tech radar), và `56`–`57` (vùng gạch chéo với icon có màu, khối pastel theo vai trò).

Mỗi template là một spec JSON chạy được có sẵn `"strategy"` và nhãn tiếng Việt; `--extract-labels en` và `--lang en` render bản tiếng Anh mà không sửa spec.

## Không chỉ cho kỹ thuật

Một pitch kinh doanh, một khái niệm cần giảng, một đoạn note rối lúc 2 giờ sáng, một quy trình nội bộ: ý nào cũng có hình dạng riêng.

<table>
<tr><td width="50%" valign="top"><a href="evals/ghi-chu-ca-nhan/prompt.md"><img src="docs/images/y-tuong/ghi-chu-light.png" alt="Note nghỉ việc vẽ thành timeline" width="380"></a><br><b>ghi chú cá nhân</b> (người đọc: chính người viết, đọc lại sau một tuần)<br>nghỉ việc sang startup: cái sợ thật là 5 năm ngồi yên, không phải 8 tháng tiền · <a href="evals/ghi-chu-ca-nhan/prompt.md">đề bài</a></td><td width="50%" valign="top"><a href="evals/giang-day-khai-niem/prompt.md"><img src="docs/images/y-tuong/giang-day-light.png" alt="Bướm công nghiệp vẽ thành bốn dải bướm đếm được" width="380"></a><br><b>giảng dạy khái niệm</b> (người đọc: học sinh gặp tiến hoá lần đầu)<br>bướm công nghiệp: không con nào đổi màu, tỷ lệ trong quần thể đổi · <a href="evals/giang-day-khai-niem/prompt.md">đề bài</a></td></tr>
<tr><td width="50%" valign="top"><a href="evals/quy-trinh-to-chuc/prompt.md"><img src="docs/images/y-tuong/quy-trinh-light.png" alt="Duyệt chi tiền qua swimlane ba vai" width="380"></a><br><b>quy trình tổ chức</b> (người đọc: nhân viên mới nộp đề nghị chi lần đầu)<br>duyệt chi tiền: trưởng nhóm, kế toán, ngưỡng 2 triệu và hoá đơn đỏ · <a href="evals/quy-trinh-to-chuc/prompt.md">đề bài</a></td><td width="50%" valign="top"><a href="evals/y-tuong-kinh-doanh/prompt.md"><img src="docs/images/y-tuong/kinh-doanh-light.png" alt="Giảm giá hay giữ giá: nhánh nào có vòng tự chạy" width="380"></a><br><b>ý tưởng kinh doanh</b> (người đọc: chủ quán cà phê trước cuộc họp về giá)<br>đối thủ bán rẻ 10 nghìn: giữ giá vì vòng khách quen tự chạy · <a href="evals/y-tuong-kinh-doanh/prompt.md">đề bài</a></td></tr>
</table>

Với ý tưởng thô, skill viết thêm một câu "ý này thực chất nói rằng...", liệt kê khái niệm, quan hệ và chỗ căng thẳng bằng đúng chữ của người viết, rồi chọn hình theo cấu trúc của ý: vòng nhân quả, ma trận 2x2, phễu, concept map, timeline, swimlane.
Nếu có người để hỏi, skill đưa bản nháp đầu tiên và hỏi "đúng ý bạn chưa?" trước khi trau chuốt.

Bốn đề trên nằm trong `evals/`, kết quả và bài học trong `references/lessons-from-runs.md`.
Đề `nguoi-moi-mat-khau-salt` đo thẳng việc người mới có hiểu hình không: giám khảo xem PNG, đóng vai phụ huynh chưa biết lập trình và trả lời ba câu hỏi chỉ từ hình.
Chạy có đối chứng (có skill và không skill, báo `Δ`) theo `evals/README.md`.

## Bạn nhận được gì

<p align="center"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/examples/11-sequence-dark.png"><img src="docs/images/examples/11-sequence-light.png" alt="Hình sequence vẽ bằng skill" width="620"></picture></p>

Biến một đoạn văn kỹ thuật, hay một ý tưởng còn thô mới chỉ có chữ, thành hình Excalidraw nét vẽ tay - không phải hàng hộp nối mũi tên, mà hình làm cho thời gian thành độ dài, dữ liệu thành ô có giá trị thật, giới hạn thành một đường kẻ.
Skill cho Claude Code, Codex CLI, hoặc agent nào đọc được SKILL.md: bạn đưa đoạn văn, agent viết spec JSON ngắn, chạy một lệnh, ra bốn file.

```
fig.excalidraw   cảnh gốc - kéo vào excalidraw.com để sửa tiếp
fig.svg          SVG tĩnh, màu theo token var(--token), chạy chế độ sáng lẫn tối
fig-light.png    bản xem trước ở cột đọc 666px, chế độ sáng
fig-dark.png     bản xem trước, chế độ tối
```

## Cài đặt

Yêu cầu: Python 3.11+, Node.js 20.11+ (để dựng bundle Excalidraw một lần), Playwright Chromium, và font nằm sẵn trong `assets/fonts/` (không tải gì từ mạng lúc render).

```bash
git clone https://github.com/nv-minh/drawing-excalidraw-figures.git
cd drawing-excalidraw-figures
npm install && npm run bundle
python3 -m pip install -r requirements.txt && python3 -m playwright install chromium

# tự kiểm môi trường: Python, bundle, Playwright, Chromium; thiếu gì thì in đúng lệnh cài
python3 scripts/ve.py --check

# tuỳ chọn: cài lệnh toàn cục `ve` và `ve-mcp` (xem configs/mcp/ cho file cấu hình IDE/desktop)
pipx install -e .             # hoặc: uv tool install -e .  /  pip install -e .

# chạy thử ngay một ví dụ có sẵn và mở ảnh vừa render
python3 scripts/ve.py examples/03-byte-cells.json --out /tmp/fig --open
```

Thiếu Playwright thì `ve.py` in đúng một lệnh cài, không in traceback.
Chưa cài Chromium của Playwright thì `ve.py` tự dùng Chrome hoặc Edge có sẵn trên máy (SVG giống hệt), chỉ khi không có trình duyệt nào mới bảo cài.
Không có chế độ bỏ trình duyệt: hình, phép đo chữ và SVG đều do thư viện Excalidraw thật dựng trong trình duyệt.

Để Claude Code dùng như skill, đặt cả thư mục vào thư mục skill của bạn:

```bash
mkdir -p ~/.claude/skills
cp -R drawing-excalidraw-figures ~/.claude/skills/
```

Codex CLI đọc cùng chuẩn `SKILL.md`, chỉ khác thư mục cài.
Một bản duy nhất phục vụ cả hai bằng symlink:

```bash
mkdir -p ~/.codex/skills
ln -s ~/.claude/skills/drawing-excalidraw-figures ~/.codex/skills/drawing-excalidraw-figures
```

## Agent khác: Antigravity, Cursor, Gemini CLI, Copilot

Skill về bản chất là một bản dẫn Markdown cộng một CLI Python, nên agent nào đọc được file và chạy được lệnh đều dùng được - Antigravity, Cursor, Windsurf, Gemini CLI, GitHub Copilot coding agent.
Tool không có thư mục skill thì thêm vài dòng vào file rules của nó (`AGENTS.md`, `.cursor/rules`, `.windsurfrules`, `.github/copilot-instructions.md`):

```text
Khi được yêu cầu vẽ sơ đồ, đọc <đường-dẫn-đến-repo>/SKILL.md
và làm theo đúng quy trình sáu bước trong đó.
```

Bước 6 (soi hai PNG) cần agent nhìn được ảnh; các model chính đều làm được.
Model không đa phương tiện vẫn vẽ được, chỉ cần bạn tự mở PNG ra soi.

`ve.py` tự tìm thư mục `engine/` đi lên từ vị trí của nó, nên đặt ở `.claude/skills/` của người dùng hay của một dự án lớn hơn đều chạy được.

## Spec trong 30 giây

```json
{
  "_": "Người đọc THẤY pool 10 connection không đủ cho 14 request, 4 request timeout ở giây 2 trước khi connection đầu tiên trả lại ở giây 3.",
  "elements": [
    {"t":"axis","x":60,"y":352,"length":510,"gap":170,"ticks":["0s","1s","2s","3s"],"label":"t"},
    {"t":"span","x1":60,"x2":570,"y":28,"text":"10 request giữ connection 3s mỗi query · pool = 10","color":"muted"},
    {"t":"cells","id":"q","x":60,"y":46,"cw":510,"ch":13,"labels":["","","","","","","","","",""],"fill":"warn","fillStyle":"hachure"}
  ]
}
```

Chạy `python3 scripts/ve.py spec.json` là ra bốn file.
Cú pháp đầy đủ của mọi phần tử: `references/spec.md`.

Vài tiện ích đi kèm (gom theo từng luồng việc; xem [Hướng dẫn đầy đủ tính năng](#hướng-dẫn-đầy-đủ-tính-năng) bên dưới để tra bảng và câu lệnh mẫu):

```bash
# Tra cứu preset & tài nguyên offline
python3 scripts/ve.py --explain arrow frame layout           # chỉ in phần tài liệu về các loại, khoá hoặc mục này
python3 scripts/ve.py --presets redis                        # tìm trong 414 preset kỹ thuật (không gõ từ nào: in tất cả)
python3 scripts/ve.py --icons mail                           # tìm trong 294 logo công nghệ SVG + 188 icon nét vẽ tay

# Viết spec (.json / .yaml / .ve), kiểm lỗi & Auto-Fix v2
python3 scripts/ve.py arch.ve --config ve.config.json --out /tmp/fig --open
python3 scripts/ve.py spec.json --emit-dsl arch.ve           # xuất .ve Architecture DSL 1:1 gọn nhẹ
python3 scripts/ve.py spec.json --dry-run --strict           # kiểm schema + hình học tức thì (<0.2s, không mở Chromium)
python3 scripts/ve.py spec.json --fix --dry-run              # xem trước các chỉnh sửa tự động Auto-Fix v2
python3 scripts/ve.py spec.json --fix --fix-in-place         # áp dụng Auto-Fix v2 trực tiếp lên file spec

# Warm Chromium daemon, Live Studio v3 & đồng bộ layout hai chiều
python3 scripts/ve.py --daemon-start && python3 scripts/ve.py spec.json --daemon
python3 scripts/ve.py spec.json --watch                      # giữ Chromium ấm & tự render lại mỗi khi lưu file
python3 scripts/ve.py spec.json --studio --port 4321         # Live Preview Studio v3 (kéo, nối khối, inspector, Auto-Fix)
python3 scripts/ve.py spec.json --sync-layout spec.excalidraw --in-place

# Bộ nhập (13 định dạng + auto), Quét Repo, Diff & Nâng cấp hàng loạt
python3 scripts/ve.py deploy.yaml --from auto --out /tmp/fig # mermaid|compose|sql|k8s|gha|prisma|openapi|terraform|otel|excalidraw|drawio|dot|dbml|auto
python3 scripts/ve.py schema.prisma --from prisma --emit-spec -
python3 scripts/ve.py --scan . -o docs/arch --scan-render --scan-html
python3 scripts/ve.py --diff v1.json v2.json --out /tmp/diff
python3 scripts/ve.py --diff-git main..HEAD:docker-compose.yml --diff-hide-unchanged --out /tmp/diff
python3 scripts/ve.py --upgrade-dir . -o /tmp/upgrade --json # phân loại sơ đồ repo (Nhóm A/B/C/D) + báo cáo JSON/MD/HTML

# Phong cách, khổ đích, Explorer tương tác, kể chuyện, ảnh động & đồng bộ Markdown
python3 scripts/ve.py spec.json --style clean --target og --palette ocean --scale 2 --transparent
python3 scripts/ve.py spec.json --style blueprint --frameless --standalone-svg --interactive --svg-only --json
python3 scripts/ve.py spec.json --steps --steps-dim --steps-pptx --steps-apng --steps-gif --anim-delay 1000 --animate flow --out /tmp/deck
python3 scripts/ve.py --sync-md README.md docs/*.md --md-dialect github --assets-dir docs/img --check

# Pixel Visual QA, trang nhiều hình, đa ngôn ngữ & MCP server
python3 scripts/ve.py spec.json --audit-visual --strict
python3 scripts/ve.py --visual-diff base.png curr.png -o diff.png
python3 scripts/ve.py --visual-diff-dir base/ cand/ --out-diff-dir diff/ --json
python3 scripts/ve.py a.json b.json --page bai.html \
    --title "Base64 cho người mới" --caption "Hai hình đọc liền nhau"   # nhiều hình một trang, .pdf cũng được
python3 scripts/ve.py spec.json --extract-labels en          # tách nhãn ra spec.en.labels.json để dịch
python3 scripts/ve.py spec.json --lang en                    # render bản tiếng Anh (spec-en-light.png...), spec giữ nguyên
python3 scripts/ve.py spec.json --source bai.md              # liệt kê số trong hình mà bài gốc không có
ve-mcp                                                       # Warm Multimodal MCP v3 server (10 công cụ, 5 tài nguyên, 3 prompt)
```

Thêm `"$schema": "../assets/spec.schema.json"` vào spec để editor tự gợi ý và báo typo trên toàn bộ 414 preset, 294 logo, 188 icon, 21 nhóm hình, zone, style và palette. Mã Python có thể gọi trực tiếp `ve.RenderContext`, `ve.build_spec(spec, ctx=...)`, và `ve.render_spec(spec, out_dir, ctx=...)` hoàn toàn độc lập không đụng biến toàn cục.

`"caption"` trong spec (câu của bước 1) được in dưới mỗi hình trên trang `--page` và được dịch cùng nhãn.

## Tham chiếu hình ảnh

Các hình dưới đây do chính code hiện tại vẽ ra (`python3 scripts/build_reference_sheets.py`), nên bạn thấy gì ở đây thì vẽ ra đúng như vậy. Bấm vào hình để xem cỡ gốc.

### Phong cách vẽ

Đặt `"style"` trong spec hoặc dùng `--style <tên>`. `hatch` và `colorful` mang theo bảng màu riêng là `excalidraw`, các kiểu còn lại bắt đầu từ `default`. Kiểu nào cũng đổi được bảng màu bằng `--palette`.

<p align="center"><a href="docs/images/reference/styles.png"><img src="docs/images/reference/styles.png" alt="Một hệ thống nhỏ vẽ theo cả tám kiểu: hatch, colorful, sketch, polished, clean, blueprint, modern-saas, whiteboard" width="900"></a></p>

### Hình khối

Chữ ghi trên mỗi hình chính là giá trị `"t"`. `"fillStyle"` nhận `hachure` (gạch chéo), `cross-hatch` (gạch đan) hoặc `solid` (nền đặc), dùng được cho mọi hình có nền, ở mọi phong cách.

<p align="center"><a href="docs/images/reference/shapes-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/shapes-dark.png"><img src="docs/images/reference/shapes-light.png" alt="Bốn mươi loại khối trong kiểu hatch và ba kiểu tô nền" width="900"></picture></a></p>

### Mũi tên

Mũi tên cần `"from"` và `"to"`. Chữ dưới mỗi hình là phần bạn ghi thêm để có kiểu đó. `python3 scripts/ve.py --explain arrow` in ra các khoá còn lại.

<p align="center"><a href="docs/images/reference/arrows-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/arrows-dark.png"><img src="docs/images/reference/arrows-light.png" alt="Kiểu đường và nhãn, chín loại edgeKind, mười hai kiểu route, mười lăm đầu mũi tên, và các phần tử fanout, fanin, trunk, pair" width="900"></picture></a></p>

### Màu theo vai trò

Ở `hatch` và `colorful`, vai trò của khối quyết định màu: preset tự biết vai trò của nó, khối thường thì ghi `"category"`. Chữ nhỏ là tên màu để viết vào `"color"`; ghi `"color"` thì màu đó được ưu tiên. `colorful` tự vẽ thêm chú thích.

<p align="center"><a href="docs/images/reference/roles-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/roles-dark.png"><img src="docs/images/reference/roles-light.png" alt="Mười hai vai trò và màu của từng vai trò, dạng ô gạch và dạng khối pastel" width="900"></picture></a></p>

### Icon

Icon là nét vẽ cùng màu với ô. Thêm `"iconStyle": "brand"` cho một node hoặc cho cả spec để dùng logo thật; logo nào chìm mất trên nền tối thì vẫn giữ nét vẽ.

<p align="center"><a href="docs/images/reference/icons-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/icons-dark.png"><img src="docs/images/reference/icons-light.png" alt="Mười hai sản phẩm với iconStyle vector và iconStyle brand" width="900"></picture></a></p>

### Preset

`{"t": "node", "preset": "<tên>"}` vẽ ra ô tương ứng; tên dịch vụ cloud có thêm tiền tố ghi ở tiêu đề, ví dụ `aws-lambda`. `python3 scripts/ve.py --presets` in danh sách dạng chữ.

<details>
<summary><b>Đủ 414 preset, xếp theo miền</b></summary>
<br>

<p align="center"><a href="docs/images/reference/presets-1-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/presets-1-dark.png"><img src="docs/images/reference/presets-1-light.png" alt="Preset cho client, mạng biên, tính toán, database và lưu trữ, cache" width="900"></picture></a></p>
<p align="center"><a href="docs/images/reference/presets-2-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/presets-2-dark.png"><img src="docs/images/reference/presets-2-light.png" alt="Preset cho messaging, bảo mật, giám sát, AI, phần cứng, topo mạng, mẫu tích hợp" width="900"></picture></a></p>
<p align="center"><a href="docs/images/reference/presets-3-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/presets-3-dark.png"><img src="docs/images/reference/presets-3-light.png" alt="Preset cho DevOps, nền tảng dữ liệu, sổ cái, điều phối, kênh truyền, AI agent, thiết bị biên" width="900"></picture></a></p>
<p align="center"><a href="docs/images/reference/presets-4-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/presets-4-dark.png"><img src="docs/images/reference/presets-4-light.png" alt="Preset cho dịch vụ AWS, Google Cloud và Azure" width="900"></picture></a></p>

</details>

### Hai phiên bản, và vẽ từng bước

`python3 scripts/ve.py --diff cu.json moi.json` tô màu phần được thêm, bị bỏ hoặc bị sửa, phần còn lại để xám.

<p align="center"><a href="docs/images/reference/diff-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/diff-dark.png"><img src="docs/images/reference/diff-light.png" alt="Một hệ thống nhỏ so với phiên bản kế tiếp: thêm một phần, bỏ một phần, sửa một phần, còn lại màu xám" width="900"></picture></a></p>

Ghi `"step"` cho các phần tử rồi chạy `--steps --steps-dim` để có mỗi bước một trang. Phần chưa tới thì màu xám, và mỗi khối giữ nguyên màu từ trang này sang trang khác.

<p align="center"><a href="docs/images/reference/steps-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/steps-dark.png"><img src="docs/images/reference/steps-light.png" alt="Cũng hệ thống nhỏ đó, kể trong ba trang" width="900"></picture></a></p>

### Live Studio

`python3 scripts/ve.py fig.json --studio` mở hình trong trình duyệt. Chọn một khối để đổi chữ, màu, kiểu tô nền và kích thước. Kéo chấm tròn ở cạnh khối sang khối khác để nối hai khối, rồi gõ nhãn cho mũi tên. Thanh công cụ có hoàn tác và làm lại, nhập đủ 13 định dạng, và tải về `.png`, `.svg`, `.excalidraw` hoặc `.json`.

<p align="center"><a href="docs/images/reference/studio-light.png"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/reference/studio-dark.png"><img src="docs/images/reference/studio-light.png" alt="Live Studio khi đang chọn một ô: nhãn, 17 màu, kiểu tô nền, kích thước, và spec nằm cạnh hình" width="900"></picture></a></p>

## 21 nhóm hình khối kỹ thuật & 294 logo công nghệ offline

Trong sơ đồ kiến trúc và system design, database, cache, object storage, message queue, stream, load balancer, router, CI/CD pipeline, data lakehouse hay Kubernetes pod không thể vẽ chung thành một hàng hộp chữ nhật giống hệt nhau.
Mọi thành phần giờ ánh xạ trực tiếp sang **21 nhóm hình khối vẽ tay phân biệt rõ ràng** (~65 biến thể hình dạng qua **22 miền**) kèm **294 logo thương hiệu SVG offline** (`assets/tech-logos.json`) hiển thị sắc nét ở cả chế độ sáng và tối — hỗ trợ luôn typed `sequence` actors (`preset`/`kind`/`icon`) và 3 chế độ `"iconStyle": "brand" | "vector" | "none"`.

<table>
<tr>
<td width="50%" valign="top"><a href="references/component-catalog.md"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/components/core-12-dark.png"><img src="docs/images/components/core-12-light.png" alt="12 nhóm hình khối kỹ thuật cốt lõi: client, edge/LB, service, DB 3 tầng, RAM cache, S3 bucket, EIP queue, stream pipe, observability, AI" width="380"></picture></a><br><b>12 nhóm cốt lõi (miền 1–9)</b><br><code>window</code> · <code>gateway</code> · <code>service</code> · <code>stack</code> · <code>db</code> (trụ 3 đĩa SQL, search, graph, vector, disk) · <code>cache</code> · <code>bucket</code> · <code>queue</code> · <code>pipe</code> · <code>cloud</code> · <code>monitor</code> · <code>ai</code></td>
<td width="50%" valign="top"><a href="references/component-catalog.md"><picture><source media="(prefers-color-scheme: dark)" srcset="docs/images/components/extended-8-dark.png"><img src="docs/images/components/extended-8-light.png" alt="8 nhóm hình khối kỹ thuật mở rộng: rack/GPU, Cisco router/switch/firewall/VPN, EIP patterns, DevOps Git/CI-CD/registry/flag, data warehouse/lakehouse/BI, blockchain/WAL/Merkle, K8s pod/fleet, event bus/WebSocket/ring buffer" width="380"></picture></a><br><b>8 nhóm mở rộng (miền 10–17)</b><br><code>rack</code> (server, GPU, VM, bastion) · <code>net</code> (router, switch, firewall, VPN, NAT) · <code>eip</code> (splitter, filter, wiretap, webhook) · <code>repo</code> (Git, CI/CD, registry, flag) · <code>lake</code> (warehouse, lakehouse, BI) · <code>ledger</code> (blockchain, WAL, Merkle) · <code>cluster</code> (pod, control plane, ASG) · <code>bus</code> (event bus, WebSocket, ring buffer)</td>
</tr>
</table>

Chỉ cần một dòng `{"t": "node", "preset": "..."}` để vẽ đúng hình khối, ký hiệu phân loại và logo công nghệ (`python3 scripts/ve.py --presets` liệt kê đủ **414 preset**; bảng tra cứu đầy đủ tại [references/component-catalog.md](references/component-catalog.md)):

```json
{"t":"node","preset":"nginx","id":"lb","x":0,"y":20}
{"t":"node","preset":"nestjs","id":"api","x":160,"y":24,"replicas":3,"color":"l4"}
{"t":"node","preset":"redis","id":"rd","x":360,"y":0,"sub":"TTL 60s"}
{"t":"node","preset":"postgres","id":"pg","x":360,"y":100,"text":"orders"}
```

## Luật chịu lực

**Vẽ HÌNH DẠNG của ý tưởng, không vẽ danh sách thành phần.**
Một hàng hộp chữ nhật nối mũi tên chỉ nói "A gọi B" - điều một câu văn đã nói xong.
Hình tốt làm cho thời gian thành độ dài, dữ liệu thành ô có giá trị thật, giới hạn thành một đường kẻ, sự cố thành một nét đỏ.

Skill rút ra từ khoảng 600 hình Excalidraw thật của Hello Interview và bộ mẫu của chủ sở hữu:
không đoán, mọi luật đều có nguồn ghi trong `references/sources.md`.

## Quy trình sáu bước

1. Chỗ nào chưa rõ mà làm hình khác đi (người đọc, phạm vi, kiểu vẽ, số liệu) thì hỏi một lượt trước khi vẽ, kèm gợi ý; đề đã rõ thì vẽ luôn; không ai trả lời thì tự chọn và ghi rõ giả định. Xác định người đọc đã biết gì (người mới, dev, chuyên gia), liệt kê thuật ngữ cần giải thích ngay trong hình, chọn chế độ cô đọng hay giải thích cho người mới. Rồi viết đúng một câu: "Nhìn hình này, người đọc THẤY ... mà đoạn văn không cho thấy." Không viết được câu đó thì không vẽ.
2. Ghi danh sách sự thật: actor, bước, nhánh lỗi, số thật lấy nguyên từ nguồn. Với ý tưởng thô: khái niệm, quan hệ, chỗ căng thẳng và điều người viết muốn người đọc tin.
3. Chọn loại hình theo cái cần thấy (sequence, swimlane, state, ER, byte cells, timeline, threshold...).
4. Viết spec JSON - chép template từ `examples/`, không viết từ đầu.
5. Render bằng `ve.py`.
6. Mở cả hai PNG ra soi, sửa tới khi hình nói được câu của bước 1 với đúng người đọc đó. Tool xanh chưa có nghĩa là hình đọc được.

Hình đúng dữ kiện vẫn có thể vô dụng nếu giả định người đọc đã biết Base64, heap hay JIT: vì vậy bước 1 hỏi trình độ trước tiên, và ghi ra những gì người đọc chắc chắn biết.
Đã dùng một thứ mỗi ngày chưa chắc đã biết nó chạy thế nào bên trong: một dev Java gọi `Base64.decode` suốt ngày vẫn có thể không biết 4 ký tự đổi thành 3 byte, nên bước 2 liệt kê cả những điều hình coi như đương nhiên mà không viết ra.
Với người mới, skill đi từ ví dụ đời thường sang cơ chế, ghi một câu bằng lời bên cạnh từng phần, và có sẵn loại hình "flow giải thích từng bước" (`30-explained-flow`): số bước, một dòng mô tả, một ví dụ nhỏ bên cạnh.
Chủ đề bảo mật thì vẽ cơ chế và cách phòng thủ, dừng trước mọi thứ dùng được như hướng dẫn tấn công (chi tiết trong `SKILL.md`).

Mỗi loại nội dung có chiến lược riêng (`references/strategies.md`): luồng nghiệp vụ, tương tác giữa hệ thống, sự cố, lỗ hổng, kiến trúc, cơ chế, mô hình dữ liệu, lựa chọn, khái niệm, tổng hợp kiến thức, ghi chú, vấn đề đời sống, ý tưởng thô.
Chiến lược nói nên vẽ mấy hình, theo thứ tự nào, loại hình nào, và luật dẫn mắt nào bắt buộc; ghi `"strategy"` vào spec thì tool kiểm theo đúng loại đó.
Sau khi tool xanh, skill đưa PNG cho một "mắt lạ" (subagent chỉ biết trình độ người đọc, không đọc bài gốc) hỏi bốn câu: mắt bắt đầu ở đâu, hình nói gì, chữ nào không hiểu, phần nào lạc lõng.
Rồi đổi vai: người review hiểu mọi chữ trên hình, nên thay vì chỉ hỏi "bạn không hiểu gì", skill nhờ họ liệt kê những gì hình coi như người đọc đã biết; điều người đọc không biết mà hình không nói là một lỗ hổng, nặng hơn một từ lạ.

## Mười ba chiến lược, mỗi loại một hình mẫu

Mỗi loại nội dung có một cách kể riêng: quy trình đi theo bước, sự cố đi theo thời gian, khái niệm cần một hình ảnh quen.
Bước 1 của skill chọn chiến lược theo nội dung, chi tiết trong `references/strategies.md`.
Mười ba hình dưới đây, mỗi hình một đề bài giả định (Java4Shell là sự cố thật) và một người đọc khác nhau.
Mỗi hình qua ít nhất ba vòng phản biện: mỗi vòng một reviewer mới, chỉ được xem ảnh và trình độ người đọc, kể lại hình nói gì và chỉ ra chữ nào khó hiểu.
Hình dừng khi reviewer kể lại đúng ý chính.
Một dev Java trong team sau đó vẫn nói bộ hình Java4Shell "nhìn không hiểu, thiếu thông tin về JDK, Base64 và padding", dù mọi thuật ngữ trên hình đều có chú giải.
Vì vậy reviewer giờ còn đổi vai và liệt kê những gì hình coi như người đọc đã biết; mẫu lỗ hổng thành bộ hai hình, hình 1 nêu trường hợp bình thường trước rồi trỏ sang hình 2.
Bấm vào hình để đọc đề bài.
Để biết skill có tổng quát không, bốn agent mới vẽ thêm 13 đề khác, mỗi đề một lần, không góp ý: 8/13 hình qua reviewer khó tính ngay lần đầu, phần còn lại cần thêm bước "mắt lạ" ở bước 6 (chi tiết trong `references/lessons-from-runs.md`).

<table>
<tr><td width="50%" valign="top"><a href="docs/images/chien-luoc/process-flow/de-bai.md"><img src="docs/images/chien-luoc/process-flow/process-flow-light.png" alt="quy trình: đổi trả hàng qua 4 vai, hoàn tiền không chờ lên kệ" width="380"></a><br><b>quy trình</b> (người đọc: nhân viên mới bán hàng online)<br>đổi trả hàng qua 4 vai, hoàn tiền không chờ lên kệ · <a href="docs/images/chien-luoc/process-flow/de-bai.md">đề bài</a></td><td width="50%" valign="top"><a href="docs/images/chien-luoc/interaction/de-bai.md"><img src="docs/images/chien-luoc/interaction/interaction-light.png" alt="tương tác: token đổi thẳng giữa backend và Google, có PKCE" width="380"></a><br><b>tương tác</b> (người đọc: web dev lần đầu làm đăng nhập Google)<br>token đổi thẳng giữa backend và Google, có PKCE · <a href="docs/images/chien-luoc/interaction/de-bai.md">đề bài</a></td></tr>
<tr><td width="50%" valign="top"><a href="docs/images/chien-luoc/architecture/de-bai.md"><img src="docs/images/chien-luoc/architecture/architecture-light.png" alt="kiến trúc: 9 trên 10 lượt đọc dừng ở bản chép nhanh" width="380"></a><br><b>kiến trúc</b> (người đọc: sinh viên kinh tế năm 1)<br>9 trên 10 lượt đọc dừng ở bản chép nhanh · <a href="docs/images/chien-luoc/architecture/de-bai.md">đề bài</a></td><td width="50%" valign="top"><a href="docs/images/chien-luoc/data-model/de-bai.md"><img src="docs/images/chien-luoc/data-model/data-model-light.png" alt="mô hình dữ liệu: khoá chính nào cho bài hát lặp lại trong playlist" width="380"></a><br><b>mô hình dữ liệu</b> (người đọc: DBA PostgreSQL)<br>khoá chính nào cho bài hát lặp lại trong playlist · <a href="docs/images/chien-luoc/data-model/de-bai.md">đề bài</a></td></tr>
<tr><td width="50%" valign="top"><a href="docs/images/chien-luoc/incident/de-bai.md"><img src="docs/images/chien-luoc/incident/incident-light.png" alt="sự cố: một dòng cấu hình làm đầy đĩa Postgres sau 8 giờ" width="380"></a><br><b>sự cố</b> (người đọc: backend dev không trực on-call)<br>một dòng cấu hình làm đầy đĩa Postgres sau 8 giờ · <a href="docs/images/chien-luoc/incident/de-bai.md">đề bài</a></td><td width="50%" valign="top"><a href="docs/images/chien-luoc/mechanism/de-bai.md"><img src="docs/images/chien-luoc/mechanism/mechanism-light.png" alt="cơ chế: TCP Reno: 3 dup ACK và timeout để lại hai vết khác nhau" width="380"></a><br><b>cơ chế</b> (người đọc: chuyên gia TCP)<br>TCP Reno: 3 dup ACK và timeout để lại hai vết khác nhau · <a href="docs/images/chien-luoc/mechanism/de-bai.md">đề bài</a></td></tr>
<tr><td width="50%" valign="top"><a href="docs/images/chien-luoc/vulnerability/de-bai.md"><img src="docs/images/chien-luoc/vulnerability/vulnerability-light.png" alt="lỗ hổng: Java4Shell: ghi tràn 62 byte ra ngoài mảng" width="380"></a><br><b>lỗ hổng</b> (người đọc: dev Java ít kinh nghiệm bảo mật)<br>Java4Shell: ghi tràn 62 byte ra ngoài mảng · <a href="docs/images/chien-luoc/vulnerability/de-bai.md">đề bài</a> · <a href="docs/images/chien-luoc/vulnerability/vulnerability-2-vi-sao-light.png">hình 2: vì sao</a></td><td width="50%" valign="top"><a href="docs/images/chien-luoc/decision/de-bai.md"><img src="docs/images/chien-luoc/decision/decision-light.png" alt="quyết định: tiền thưởng đi qua ba câu hỏi theo thứ tự" width="380"></a><br><b>quyết định</b> (người đọc: kế toán chưa đầu tư bao giờ)<br>tiền thưởng đi qua ba câu hỏi theo thứ tự · <a href="docs/images/chien-luoc/decision/de-bai.md">đề bài</a></td></tr>
<tr><td width="50%" valign="top"><a href="docs/images/chien-luoc/concept/de-bai.md"><img src="docs/images/chien-luoc/concept/concept-light.png" alt="khái niệm: lãi kép: phần lãi của lãi phình dần" width="380"></a><br><b>khái niệm</b> (người đọc: người mới đi làm, mở sổ tiết kiệm đầu tiên)<br>lãi kép: phần lãi của lãi phình dần · <a href="docs/images/chien-luoc/concept/de-bai.md">đề bài</a></td><td width="50%" valign="top"><a href="docs/images/chien-luoc/knowledge-summary/de-bai.md"><img src="docs/images/chien-luoc/knowledge-summary/knowledge-summary-light.png" alt="tổng hợp kiến thức: ba định luật Newton cùng trả lời: lực làm gì" width="380"></a><br><b>tổng hợp kiến thức</b> (người đọc: học sinh lớp 10 ôn thi)<br>ba định luật Newton cùng trả lời: lực làm gì · <a href="docs/images/chien-luoc/knowledge-summary/de-bai.md">đề bài</a></td></tr>
<tr><td width="50%" valign="top"><a href="docs/images/chien-luoc/note/de-bai.md"><img src="docs/images/chien-luoc/note/note-light.png" alt="ghi chú: đêm ngủ muộn nhất là đêm mang điện thoại vào phòng" width="380"></a><br><b>ghi chú</b> (người đọc: chính người viết, đọc lại sau một tuần)<br>đêm ngủ muộn nhất là đêm mang điện thoại vào phòng · <a href="docs/images/chien-luoc/note/de-bai.md">đề bài</a></td><td width="50%" valign="top"><a href="docs/images/chien-luoc/life-problem/de-bai.md"><img src="docs/images/chien-luoc/life-problem/life-problem-light.png" alt="vấn đề đời sống: vòng thiếu tiền, bị lãi, càng thiếu, và chỗ chặn nó" width="380"></a><br><b>vấn đề đời sống</b> (người đọc: hai vợ chồng tự xem)<br>vòng thiếu tiền, bị lãi, càng thiếu, và chỗ chặn nó · <a href="docs/images/chien-luoc/life-problem/de-bai.md">đề bài</a></td></tr>
<tr><td width="50%" valign="top"><a href="docs/images/chien-luoc/idea/de-bai.md"><img src="docs/images/chien-luoc/idea/idea-light.png" alt="ý tưởng: tủ đồ chung chỉ đáng làm cho đồ đắt mà ít dùng" width="380"></a><br><b>ý tưởng</b> (người đọc: ban quản trị toà nhà)<br>tủ đồ chung chỉ đáng làm cho đồ đắt mà ít dùng · <a href="docs/images/chien-luoc/idea/de-bai.md">đề bài</a></td></tr>
</table>

## Hướng dẫn đầy đủ tính năng

Toàn bộ tính năng v5 dưới đây đều được viết bằng Python 3.11+ stdlib thuần trên nền bundle Excalidraw cục bộ, đối chiếu trực tiếp với cờ CLI và JSON Schema thực tế.

### Định dạng viết spec & Cấu hình dự án

| Định dạng / Cấu hình | Phần mở rộng | Khả năng chính |
| --- | --- | --- |
| **JSON + JSON Schema** | `.json` | Spec khai báo chuẩn có tự động gợi ý và báo typo qua `"$schema": "../assets/spec.schema.json"` trên đủ **102** loại phần tử, **414** preset, **294** logo thương hiệu và **188** icon. |
| **YAML gốc** | `.yaml`, `.yml` | Trình đọc YAML thuần Python (`ve_yaml.py`, không cần PyYAML) dùng chung hoàn toàn schema với JSON. |
| **`.ve` Architecture DSL gọn nhẹ** | `.ve` | Ngôn ngữ DSL 1:1 biên dịch xuôi/ngược (`ve_dsl.py`) gồm chỉ thị đầu file, khối `zone`/`frame` lồng nhau, preset ngữ nghĩa và cổng chặn mã màu hex; xuất ngược từ mọi spec bằng `--emit-dsl [PATH\|-]`. |
| **Cấu hình cấp dự án** | `ve.config.json`, `.verc.json` | Tự động tìm ngược lên thư mục gốc repo (ghi đè bằng `--config PATH`, bỏ qua bằng `--no-config`) để dùng chung `style`, `palette`, `target`, `scale`, `standaloneSvg`, `transparent`, `frameless`, `mdDialect`, `auditVisual`, `strict`, `outDir`, `lang` và `brand`. |

Ví dụ `.ve` Architecture DSL gọn 8 dòng (hợp lệ tuyệt đối và chuyển đổi hai chiều 1:1 với `--emit-dsl`):

```text
title "Order API"
layout dag-auto
style clean
zone vpc[aws-vpc] "Production VPC" {
  api[nestjs, replicas=3]: "Order API"
  pg[postgres]: "Orders DB"
}
api -> pg: "SQL" {color: l4}
```

```bash
python3 scripts/ve.py arch.ve --out /tmp/fig                 # render trực tiếp file .ve, .yaml hoặc .json
python3 scripts/ve.py spec.json --emit-dsl arch.ve           # chuyển bất kỳ spec JSON/YAML nào sang .ve DSL gọn
```

Cấu hình mặc định toàn dự án trong `ve.config.json` (hoặc `.verc.json`):

```json
{
  "style": "clean",
  "palette": "ocean",
  "target": "docs",
  "scale": 2,
  "standaloneSvg": true,
  "mdDialect": "github",
  "auditVisual": true,
  "outDir": "docs/images",
  "brand": { "name": "Acme Engineering", "accent": "l4" }
}
```

### Bộ bố cục, Định tuyến thông minh & 102 loại phần tử

**Các chế độ bố cục (`"layout"` trong spec):** bỏ trống tọa độ để `ve_autolayout.py` tự sắp xếp node, vùng chứa và đường nối; hoặc kết hợp tọa độ thủ công (`manual`) cùng định vị tương đối (`rightOf`, `below`, `leftOf`, `above`, `centerX`, `centerY`, `alignLeft`/`alignRight`/`alignTop`/`alignBottom`).

| Chế độ bố cục | Phù hợp cho | Tùy chọn & Hành vi chính |
| --- | --- | --- |
| `dag-auto` | Đa số sơ đồ kiến trúc & pipeline | Mô phỏng cả `dag-lr` lẫn `dag-tb` (kèm gập serpentine cho chuỗi dài) theo khổ `--target` để tối ưu cỡ chữ đọc rõ nhất; hỗ trợ `labelAwareGap`. |
| `dag-lr` | Luồng dữ liệu / request trái-sang-phải | Bố cục Sugiyama phân tầng có phá chu trình tất định, giảm cắt chéo barycenter và `rankGap`/`nodeGap`/`align`. |
| `dag-tb` | Kiến trúc phân lớp dọc, bài viết cột hẹp | Bố cục Sugiyama từ trên xuống tối ưu cho cột đọc 666px. |
| `radial` | Mô hình hub-and-spoke, event mesh, hình sao | Vòng tròn BFS đồng tâm xoay quanh node `center` chỉ định hoặc hub nhiều kết nối nhất (`radius`, `ringGap`, `startAngle`). |
| `grid` | Danh mục dịch vụ & bảng thành phần | Cột rộng đều và hàng cao đều (`cols`, `gapX`, `gapY`). |
| Cụm vùng lồng nhau + định vị tương đối | Nhiều VPC, K8s namespace, ranh giới C4 | `frame`, `cloudzone`, `k8s`, `state` và `c4` dùng `contains: [...]` được đóng gói Sugiyama theo cụm từ dưới lên nên khung tự ôm không bao giờ đè nhau; tinh chỉnh từng node với `rightOf`, `below`, `centerY` và gắn `tag` gọn trên thanh tiêu đề `entity`/`table`. |

**Định tuyến thông minh & đường nối (`ve_connectors.py` + `ve_routing.py`):**

| Tính năng định tuyến / đường nối | Cú pháp / Thuộc tính | Tác dụng |
| --- | --- | --- |
| **Định tuyến A* vuông góc tránh vật cản** | `route: "astar"` | Thuật toán A* trên lưới nhìn thấy Hanan thưa kèm phạt góc gập 90 độ, tránh cắt nhau và tách hành lang song song `SegmentTracker` để dây không xuyên hộp hay chồng khít lên nhau. |
| **Định tuyến tự động & vuông góc** | `route: "auto"`, `hv`, `vh`, `hvh`, `vhv` | Tự chọn đường né vật cản và tự động chuyển sang A* trên đồ thị dày đặc. |
| **Bo góc vuông & đường vòng U-turn** | `elbow: true`, `corner`, `u-top` / `u-bottom` / `u-left` / `u-right` | Các đoạn thẳng nối nhau bằng cung bo tròn sắc gọn cùng đường vòng chữ U né hộp chắn. |
| **Macro đa đường nối** | `fanout`, `fanin`, `pair`, `double: true` | Bus chia nhánh 1-sang-N (`fanout`), bus gom N-về-1 (`fanin`), cặp mũi tên request/response song song (`pair`) và đường nét đôi (`double`). |
| **Tự giãn cổng, cầu nhảy & thẻ nhãn** | `autoSpread`, `jumps: true`, `step`, `protocol`, `pill` | Tự phân bố đều cổng khi nhiều mũi tên bám cùng cạnh hộp, vẽ cung nhảy tại điểm cắt và gắn số bước tròn hoặc thẻ giao thức. |
| **Ràng buộc Excalidraw v2 gốc** | Tự động khi xuất `.excalidraw` | Gom nhóm `groupIds`, neo hai chiều `startBinding`/`endBinding`/`boundElements`, seed tất định và thẻ `customData.veId` để kéo thả trên excalidraw.com luôn khớp liền mạch. |

**Tổng quan đủ 102 loại phần tử** (mọi phần tử đều hỗ trợ thêm siêu liên kết `link` và chú giải nổi `tooltip`):

| Nhóm | Số lượng | Các loại phần tử (`"t"`) |
| --- | --- | --- |
| **Hình khối cơ bản** | 23 | `box`, `card`, `ellipse`, `diamond`, `person`, `actor`, `doc`, `lb`, `text`, `icon`, `image`, `start`, `end`, `raw`, và hình học `hexagon`, `octagon`, `parallelogram`, `trapezoid`, `chevron`, `stadium`, `cylinder`, `banner`, `pill` |
| **21 nhóm hình kỹ thuật + `node`** | 22 | `node` (**414** preset qua 22 miền, **294** logo SVG thương hiệu, **188** icon), cùng các loại gọi trực tiếp: `window`, `gateway`, `service`, `stack`, `db`, `cache`, `bucket`, `queue`, `pipe`, `cloud`, `monitor`, `ai`, `rack`, `net`, `eip`, `repo`, `lake`, `ledger`, `cluster`, `bus` và `cloudsvc` (hình riêng của AWS / GCP / Azure) |
| **Đường nối & Macro** | 6 | `arrow`, `line`, `pair`, `fanout`, `fanin`, `trunk` |
| **Khung chứa, Vùng & Bố cục** | 12 | `frame`, `cloudzone`, `k8s`, `c4`, `boundary`, `group`, `row`, `col`, `grid`, `anchor`, `isostack`, `isoscene` (mặt phẳng 2.5D) |
| **Khối `code` thông minh, Dữ liệu & Định lượng** | 19 | `code` (`lineNumbers`, `startLine`, `highlight`, `diff`, neo từng dòng `<id>.line.<N>`), `cells`, `table`, `entity`, `axis`, `span`, `plot`, `bar`, `donut`, `ring`, `matrix`, `funnel`, `trace`, `sankey`, `packet`, `datastruct`, `context_window`, `radar`, `comparison` |
| **Sơ đồ có cấu trúc & Mô hình mở rộng** | 12 | `sequence` (actor theo vai trò + thanh activation), `swimlane` (ngang & dọc), `lanes`, `state` (lồng nhau), `uml` (3 ngăn), `flow`, `steps`, `tree`, `gantt`, `mindmap`, `wireframe` (mockup UI + neo vùng con), `legend` |
| **Chú thích & Điểm nhấn** | 8 | `note`, `callout` (phễu phóng to), `badge`, `brace`, `sticky`, `bubble`, `check`, `cross` |

### 13+1 Bộ nhập không phụ thuộc ngoài & 9 loại Mermaid

Chuyển đổi trực tiếp sơ đồ, schema, IaC hoặc telemetry sẵn có sang spec chuẩn hóa token với `--from <format>` (100% Python stdlib, chống XXE XML, giới hạn 4 MiB). Dùng `--from auto` để tự nhận diện cả **13** định dạng, `--emit-spec <path|->` để xuất JSON hoặc `--emit-dsl <path|->` để xuất `.ve` DSL.

| Nhóm | Định dạng `--from` | Nguồn đầu vào & Ánh xạ đầu ra |
| --- | --- | --- |
| **Bộ Mermaid (9 loại)** | `mermaid` | `flowchart`/`graph`, `sequenceDiagram`, `erDiagram`, `stateDiagram-v2`, `classDiagram`, `gantt`, `mindmap`, `pie` và `timeline` ánh xạ trực tiếp sang khối gốc (`dag-auto`, `sequence`, `entity`, `state`, `uml`, `gantt`, `mindmap`, `donut`, `steps`). |
| **Hạ tầng & Mã nguồn (7)** | `compose` | Docker Compose YAML (`services`, `depends_on`, networks, volumes) -> preset ngữ nghĩa (`postgres`, `redis`, `nginx`, ...) + vùng chứa. |
| | `sql` | SQL DDL (`CREATE TABLE`, `PRIMARY KEY`, `FOREIGN KEY`) -> sơ đồ ERD `entity` kiểu chân chim. |
| | `k8s` | Kubernetes YAML (Deployment, Service, Ingress, ConfigMap, StatefulSet, Namespace) -> sơ đồ `k8s` + `cloudzone`. |
| | `gha` | GitHub Actions workflow (`on`, `jobs`, `needs`, `steps`) -> luồng pipeline CI/CD nhiều tầng. |
| | `prisma` | Prisma `schema.prisma` (model, relation, enum) -> sơ đồ ERD `entity` chân chim. |
| | `openapi` | OpenAPI 3.x / Swagger 2.0 JSON hoặc YAML -> bản đồ API endpoint & service. |
| | `terraform` | Terraform `.tf` HCL hoặc `terraform show -json` -> khung `cloudzone` theo hãng cloud + đồ thị tài nguyên. |
| **Telemetry & Sơ đồ (5)** | `otel` | OpenTelemetry OTLP JSON, Jaeger JSON hoặc mảng span phẳng -> biểu đồ thác nước `trace` có tô nổi lỗi. |
| | `excalidraw` | Cảnh `.excalidraw` JSON sẵn có -> biên dịch ngược sang spec `ve` sạch, tự quy đổi mã màu hex về token gần nhất. |
| | `drawio` | Draw.io / diagrams.net XML (`<mxfile>` / `<mxGraphModel>`, dạng thường hoặc nén deflate) -> spec `ve` chuẩn token. |
| | `dot` | Graphviz DOT (`digraph`/`graph`, `subgraph cluster_*`) -> spec cụm vùng `dag-auto`. |
| | `dbml` | DBML (`Table`, `Ref`, `Enum`, `TableGroup`) -> sơ đồ ERD `entity` chân chim. |
| **Tự nhận diện (+1)** | `auto` | Tự phân tích nội dung file và chọn đúng 1 trong **13** bộ nhập ở trên. |

```bash
python3 scripts/ve.py diagram.mmd --from auto --out /tmp/fig             # tự nhận diện 1 trong 13 định dạng
python3 scripts/ve.py trace.json --from otel --emit-spec trace.spec.json # OTLP/Jaeger JSON -> spec trace waterfall
python3 scripts/ve.py schema.prisma --from prisma --emit-spec -          # xuất spec JSON chuẩn ra stdout
python3 scripts/ve.py legacy.excalidraw --from excalidraw --emit-dsl -   # biên dịch ngược sang .ve DSL gọn nhẹ
```

### Xuất bản, Trình khám phá tương tác, Kể chuyện & Xuất ảnh động

| Khả năng | Cờ CLI | Chi tiết |
| --- | --- | --- |
| **Chủ đề, 8 Phong cách & 13 Bảng màu WCAG** | `--style sketch\|clean\|blueprint\|modern-saas\|whiteboard\|polished\|hatch\|colorful`, `--palette <tên>\|<file.json>`, `--standalone-svg` | Xuất SVG & PNG Sáng/Tối theo token; `--standalone-svg` khoanh vùng biến trong `svg[data-ve-fig]` kèm `@media (prefers-color-scheme: dark)` để nhúng trên GitHub/Notion không làm bẩn `:root`. |
| **Khổ đích & Tinh chỉnh xuất bản** | `--target article\|docs\|slide\|wide\|og`, `--scale 2`, `--transparent`, `--frameless`, `--svg-only`, `--page out.html\|out.pdf` | Khổ cột linh hoạt (`article` 666px, `docs` 1040px, `slide` 1180x680, `wide` 1200px, `og` thẻ chia sẻ mạng xã hội `1200x630`), PNG Retina `@2x`, nền trong suốt RGBA và trang HTML/PDF gộp nhiều hình. |
| **SVG tương tác & HTML Explorer offline** | `link` / `tooltip` trên phần tử, `--interactive`, `--scan-html` | Gắn thẻ `<a target="_blank" rel="noopener noreferrer">` và `<title>` an toàn vào SVG (`T.audit(svg) == []`), đồng thời xuất trang HTML Architecture Explorer một file chạy offline có pan/zoom, tìm nhanh node, chuyển Sáng/Tối + 13 bảng màu, thẻ tooltip nổi, tab đa góc nhìn `--scan-html` và CSP nghiêm ngặt. |
| **Kể chuyện từng bước & Xuất PPTX** | `--steps`, `--steps-dim`, `--steps-html` / `--no-steps-html`, `--steps-pptx`, `--pptx-theme light\|dark`, `--pptx-aspect 16:9\|4:3` | Mở dần kiến trúc phức tạp từng khung dưới dạng bộ slide HTML tương tác hoặc file PowerPoint `.pptx` chuẩn ECMA-376 không phụ thuộc ngoài. |
| **APNG / GIF89a thuần Python & SVG động CSS** | `--steps-apng`, `--steps-gif`, `--anim-delay <ms>`, `--anim-theme light\|dark`, `--animate flow\|pulse\|steps` | Bộ mã hóa `.apng` W3C RGBA và `.gif` CompuServe thuần stdlib không cần Pillow/ffmpeg (`ve_anim_export.py`), cùng SVG động CSS theo token màu. |
| **Đồng bộ Markdown (5 chuẩn)** | `--sync-md <files>`, `--md-dialect github\|obsidian\|slidev\|marp\|docusaurus`, `--md-format png\|svg`, `--include-mermaid`, `--assets-dir`, `--collapse-source`, `--check` | Chỉ render lại các khối `excalidraw`/`ve` (và tùy chọn Mermaid) bị thay đổi rồi cập nhật thẻ `<!-- ve:begin -->`/`<!-- ve:end -->` theo đúng cú pháp: GitHub `<picture>`, Obsidian `![[...]]`, Slidev UnoCSS `<img>`, Marp `![w:900 center]` hoặc Docusaurus `<ThemedImage>`. |

```bash
python3 scripts/ve.py spec.json --style clean --target og --palette ocean --scale 2 --transparent
python3 scripts/ve.py spec.json --standalone-svg --interactive --out /tmp/explorer
python3 scripts/ve.py spec.json --steps --steps-dim --steps-pptx --steps-apng --steps-gif --anim-delay 1000 --animate flow --out /tmp/deck
python3 scripts/ve.py --sync-md docs/*.md --md-dialect docusaurus --assets-dir docs/img --check
```

### Tự động hoá, Nâng cấp, Pixel Visual QA & Live Studio v3

| Khả năng | CLI / File | Chi tiết |
| --- | --- | --- |
| **Quét Repo thành kiến trúc sống** | `--scan <repo>`, `--scan-render`, `--scan-html`, `--scan-diagrams`, `--scan-max-modules` | Bộ phân tích mã nguồn thuần Python sinh trọn gói Living Architecture Pack (`overview`, `module-deps`, `erd`, `ci-cd`, `infra`, `api`), `ARCHITECTURE.md` và tùy chọn HTML Explorer đa tab offline. |
| **So sánh Kiến trúc / Git Diff & GitHub Action** | `--diff <old> <new>`, `--diff-git <revA..revB:path>`, `--diff-hide-unchanged`, [`action.yml`](docs/github-action.md) | Sơ đồ so sánh tô màu thêm/xóa/sửa giữa hai file hoặc hai commit git; composite GitHub Action tái sử dụng (`mode: pr-diff \| docs-check \| both`) tự bình luận diff kiến trúc trên PR và chặn trôi tài liệu Markdown trong CI. |
| **Đánh giá nâng cấp hàng loạt & Chi phí** | `--upgrade-dir <repo>`, `--upgrade-preview`, `--upgrade-fix`, `--max-preview`, `--out`, `--json` | Phân loại toàn bộ sơ đồ trong repo thành **Nhóm A** (render sạch, 0 token AI), **Nhóm B** (cảnh báo tự sửa tất định bằng `--upgrade-fix`), **Nhóm C** (ứng viên nâng cấp lên khối v5) và **Nhóm D** (lỗi schema/biên dịch), xuất báo cáo JSON, Markdown và HTML CSP kèm ước tính chi phí token. |
| **Lint `Diagnostic`, Telemetry & Auto-Fix v2** | `ve_lint.py`, `ve_metrics.py`, `--fix`, `--fix-in-place`, `--fix-aggressive`, `--fix-rounds`, `--dry-run`, `--strict` | Phát ra bản ghi `Diagnostic` có cấu trúc cho Auto-Fix v2 sửa tất định, đi kèm telemetry chất lượng sơ đồ thuần stdlib `ve_metrics.py` (`quality_score` 0-100, số giao cắt, chồng lấn, tỷ lệ khung). |
| **Pixel Visual QA & Cổng hồi quy CI** | `--audit-visual`, `--visual-diff`, `--visual-diff-dir`, `--visual-tol`, `--visual-max-diff`, `--visual-diff-threshold` | Bộ soi PNG thuần Python ở cấp pixel (`ve_visual_qa.py`) kiểm tra cắt mép, khoảng trắng/cân bằng lề và tương phản WCAG 2.1 thực tế (thang 0-100); so sánh hồi quy từng ảnh hoặc cả thư mục gắn trực tiếp vào CI Visual QA Gate (`@1x`/`@2x`). |
| **Warm Daemon, Studio v3 & Đồng bộ Layout** | `--daemon-start` / `--daemon`, `--watch`, `--studio --port 4321`, `--sync-layout <file.excalidraw> --in-place` | Daemon Chromium ấm giúp render dưới 1 giây; Live Preview Studio v3 hỗ trợ xem Sáng/Tối/Chia đôi, kéo để dời, đổi cỡ hoặc nối khối, bảng chỉnh chữ, màu và kiểu tô nền, hoàn tác và làm lại, Auto-Fix 1 chạm, nhập đủ 13 định dạng và tải `.png`; `--sync-layout` ghi ngược chỉnh sửa kéo tay trên Excalidraw về spec JSON. |
| **Đóng gói Wheel Zero-Node & `pipx`** | `pyproject.toml`, `scripts/build_wheel_bundle.py`, `.github/workflows/release.yml` | Cung cấp lệnh toàn cục `ve` và `ve-mcp` qua `pipx` / `uv tool` / `pip`, kèm quy trình đóng gói wheel Zero-Node dựng sẵn bundle để người dùng cuối không cần cài Node.js. |

```bash
python3 scripts/ve.py --scan . -o docs/arch --scan-render --scan-html
python3 scripts/ve.py --upgrade-dir . -o /tmp/upgrade --upgrade-preview --json
python3 scripts/ve.py spec.json --audit-visual --strict && python3 scripts/ve.py --visual-diff-dir base/ cand/ --out-diff-dir diff/ --json
python3 scripts/ve.py --daemon-start && python3 scripts/ve.py spec.json --studio --port 4321
```

**Vì sao đáng dùng:**

- **Kéo chỉnh tay cực mượt & đồng bộ ngược về JSON** - `.excalidraw` mở trên excalidraw.com với toàn bộ khối phức hợp đã gom nhóm (`groupIds`), mũi tên neo dính hai chiều (`startBinding`/`endBinding`), seed tất định và thẻ `customData.veId`, kéo bất kỳ khối nào thì icon, chữ và dây nối chạy theo liền mạch — rồi chạy `--sync-layout` (hoặc kéo thả & đổi kích thước góc trong Live Studio v3) để ghi ngược tọa độ mới về spec JSON
- **Hai chế độ màu chuẩn, 8 phong cách vẽ & 13 bảng màu WCAG** - SVG tô theo token (có `--standalone-svg` khoanh vùng `svg[data-ve-fig]` tự đổi sáng/tối cho GitHub/Notion không làm bẩn `:root`), `--style hatch` (vùng nền gạch chéo, ô icon có màu) và `--style colorful` (khối pastel, mỗi vai trò một màu, tự có chú thích) cùng `sketch | clean | blueprint | modern-saas | whiteboard | polished`, `--color-mode minimal | role | cloud | provider | tier`, bảng màu `--palette default | warm | slate | ocean | pastel | cloud-vivid | nord | catppuccin | tokyo-night | solarized | forest | okabe-ito | excalidraw | <file.json>`, 5 khổ đích `--target article | docs | slide | wide | og` (thẻ chia sẻ mạng xã hội `1200x630`), `--scale 2` xuất PNG Retina sắc nét, `--transparent` / `--frameless` cho slide/Figma, và cấu hình mặc định cấp dự án qua `ve.config.json` / `.verc.json` (`--config`)
- **Tự bố trí (`dag-auto`, `radial`, `grid`), định tuyến A* vuông góc, `.ve` DSL gọn & 102 loại phần tử** - viết spec bằng JSON, YAML (`.yaml`/`.yml`) hoặc `.ve` Architecture DSL 1:1 (`--emit-dsl`), không cần ghi tọa độ với bố cục Sugiyama nhận biết cụm vùng (`dag-auto` / `dag-lr` / `dag-tb`), vòng tròn đồng tâm `radial` hoặc lưới cân đối `grid`, tránh vật cản bằng thuật toán A* vuông góc (`route: "astar"` + tách hành lang `SegmentTracker`) hoặc `route: "auto"`, gắn `link` / `tooltip` tương tác, hoặc tinh chỉnh bằng định vị tương đối (`rightOf`/`below`/`centerY`), khung `frame`/`cloudzone` tự ôm con (`contains`, `zone`, `sub`), gắn nhãn `tag` gọn trên thanh tiêu đề `entity`/`table`, ranh giới `boundary`, phễu `callout`, bo góc `elbow`, đường vòng `u-top`/`u-bottom`, tự giãn cổng, `fanout`/`fanin`/`pair`/`double`, badge `step`/`protocol`, cầu nhảy `jump`, thanh activation `sequence`, `swimlane` ngang & dọc, khối `code` thông minh (`lineNumbers`, `startLine`, `highlight`, `diff`, neo `<id>.line.<N>`), cùng **các khối mở rộng**: `c4`, `k8s`, cloud zone hãng (AWS/GCP/Azure/K8s), `uml` 3 ngăn, `state` lồng nhau, `legend` có khung/icon, `brace` `{ }`, `sticky`, `bubble`, `gantt`, `mindmap`, biểu đồ `bar` ngang/chồng, `donut`, `matrix`, `funnel`, `trace`, `sankey` và `wireframe`
- **21 nhóm hình khối kỹ thuật theo vai trò & 294 logo công nghệ offline** - database vẽ hình trụ 3 đĩa (`db`), cache là thanh RAM kèm tia sét (`cache`), object storage là xô hình thang (`bucket`), queue là kênh mở hai đầu (`queue`), stream là ống chia partition (`pipe`), load balancer là lục giác chia tải (`gateway`), cùng tủ rack/GPU (`rack`), router/switch/tường gạch firewall/VPN (`net`), bộ tách/gom/lọc/webhook EIP (`eip`), Git/CI-CD/registry/feature flag (`repo`), data warehouse/lakehouse/BI (`lake`), blockchain/WAL/Merkle (`ledger`), K8s pod/fleet (`cluster`), event bus/WebSocket/ring buffer (`bus`) — với **414 preset `node` qua 22 miền** và sequence actor có hình dạng riêng
- **Quét Repo tự động, 13+1 bộ nhập (9 loại Mermaid), Nâng cấp hàng loạt, Explorer tương tác, APNG/GIF thuần Python & 5 chuẩn Markdown** - quét kho mã nguồn thành Living Architecture Pack + `ARCHITECTURE.md` + trình khám phá HTML đa góc nhìn offline (`--scan <repo> --scan-html`), đánh giá và nâng cấp hàng loạt sơ đồ theo Nhóm A/B/C/D kèm ước tính chi phí (`--upgrade-dir <repo>`), chuyển thẳng **13 định dạng** (9 loại biểu đồ Mermaid, Docker Compose, SQL DDL, Kubernetes YAML, GitHub Actions, Prisma, OpenAPI/Swagger, Terraform, OpenTelemetry/Jaeger trace, Excalidraw, Draw.io XML, Graphviz DOT và DBML) sang spec chuẩn (`--from ...`), tự động vá lỗi hình học/bố cục (`--fix` v2), so sánh kiến trúc giữa hai file, nhánh git hoặc PR (`--diff` / `--diff-git` + GitHub Action [`action.yml`](docs/github-action.md)), đồng bộ tài liệu Markdown theo 5 chuẩn (`--sync-md --md-dialect github|obsidian|slidev|marp|docusaurus`), xuất trang Interactive HTML Explorer một file (`--interactive`), và tạo bộ slide HTML, PowerPoint `.pptx` gốc (`--steps --steps-pptx`), ảnh động APNG/GIF89a thuần Python (`--steps-apng` / `--steps-gif`) hoặc SVG động CSS (`--animate flow|pulse|steps`)
- **Kiểm định Pixel Visual QA, Warm Daemon, Studio v3, Wheel Zero-Node & Warm Multimodal MCP v3** - soi ảnh PNG ở cấp pixel để bắt lỗi cắt mép, cân bằng lề và tương phản WCAG 2.1 thực tế (`--audit-visual`), chặn hồi quy từng ảnh (`--visual-diff`) hoặc cả thư mục (`--visual-diff-dir`) cùng CI Visual QA Gate, chuẩn hoá chẩn đoán `Diagnostic` có cấu trúc + telemetry thuần stdlib `ve_metrics.py`, cài lệnh `ve` & `ve-mcp` qua `pipx` hoặc gói wheel Zero-Node dựng sẵn bundle (`.github/workflows/release.yml`, mẫu cấu hình tại [`configs/mcp/`](configs/mcp/README.md)), giữ Chromium ấm (`--daemon`), chỉnh sửa trực quan trong Live Studio v3 (`--studio`), kiểm lỗi tức thì <0.2s không cần Chromium với `--dry-run` / `--strict` + `assets/spec.schema.json`, hoặc gọi `ve-mcp` qua stdio JSON-RPC 2.0 (**10 công cụ** gồm `render_diagram` chạy qua warm daemon hỗ trợ trả ảnh PNG base64 `include_images`, `get_template` và `polish_and_render`, kèm MCP Resources & Prompts)
- **Offline hoàn toàn sau khi cài & Interactive Gallery** - engine, font, 294 logo SVG thương hiệu và 188 icon nét vẽ tay nằm sẵn trong repo; thử đổi trực tiếp phong cách, bảng màu và sáng/tối tại [Interactive Gallery Playground](https://drawing-excalidraw-figures.vercel.app/#playground)
- **Tool gác cổng** - chặn chữ tràn, mũi tên xuyên hộp, màu sai token và lỗi typo schema (`did you mean?`) ngay lúc render, phát hiện cắt mép/tương phản kém ở cấp pixel với `--audit-visual` / `--visual-diff`, đồng thời tự sửa phần lớn va chạm hình học bằng `--fix`; phần còn lại mắt bạn quyết định

### Warm Multimodal MCP v3 (`ve-mcp`)

Chạy `ve-mcp` (hoặc `python3 scripts/mcp_server.py`) qua stdio JSON-RPC 2.0 (tự nhận diện cả NDJSON lẫn framing LSP `Content-Length`). Lệnh render mặc định chạy qua warm Chromium daemon (`use_daemon: true`, tự dự phòng render trực tiếp khi lỗi transport; đặt `VE_MCP_NO_DAEMON=1` để tắt hẳn daemon), hỗ trợ trả khối ảnh PNG base64 đa phương tiện (`include_images`, `image_themes`, `max_image_bytes`), dịch nhãn (`lang`, `labels`) và khoanh vùng bảo mật thư mục (`VE_MCP_ALLOWED_OUT_ROOTS`, `VE_MCP_ALLOWED_SCAN_ROOTS`). Mẫu cấu hình sẵn cho Claude Desktop, Cursor, Antigravity và VS Code nằm tại [`configs/mcp/README.md`](configs/mcp/README.md).

**Công cụ MCP (10):**

| Công cụ | Chức năng |
| --- | --- |
| `validate_spec` | Kiểm schema nghiêm ngặt, biên dịch macro/auto-layout và lint hình học thuần Python (không mở Chromium). |
| `search_presets` | Tra cứu đủ **414** preset ngữ nghĩa, **294** logo SVG thương hiệu offline, **188** icon và **21** nhóm hình khối. |
| `import_source` | Chuyển đổi bất kỳ định dạng nào trong **13** nguồn (`mermaid`, `compose`, `sql`, `k8s`, `gha`, `prisma`, `openapi`, `terraform`, `otel`, `excalidraw`, `drawio`, `dot`, `dbml` hoặc `auto`) sang spec JSON hợp lệ. |
| `render_diagram` | Render qua warm daemon (có dự phòng trực tiếp) ra `.excalidraw`, `.svg` chuẩn token (standalone/animated), PNG Sáng/Tối, tùy chọn trả ảnh base64 `include_images`, `lang`/`labels` và `audit_visual`. Trả về đường dẫn file (trong thư mục tạm mới nếu không đưa `out_dir`); thêm `include_svg` nếu cần nội dung SVG. |
| `autofix_spec` | Tự động vá lặp các cảnh báo hình học (hộp chật, chồng đè, kẹt nhãn) không cần Chromium. |
| `diff_diagrams` | So sánh hai spec hoặc hai nguồn kiến trúc thành sơ đồ diff tô màu, tóm tắt cấu trúc và báo cáo Markdown. |
| `scan_repository` | Quét repo thuần Python tạo Living Architecture Pack (`overview`, `module-deps`, `erd`, `ci-cd`, `infra`, `api`) và `ARCHITECTURE.md`. |
| `audit_visual` | Kiểm định Visual QA cấp pixel thuần Python (cắt mép, khoảng trắng, cân bằng lề, tương phản WCAG 2.1, điểm 0-100) trên một PNG hoặc cặp Sáng/Tối. |
| `get_template` | Liệt kê hoặc lấy động bất kỳ template nào trong **58** mẫu ở `examples/*.json` theo tên gốc, tên file, số thứ tự hoặc từ khóa. |
| `polish_and_render` | Quy trình tự hoàn thiện một lệnh: kiểm lỗi, tự vá lặp, render qua warm daemon (`lang`/`labels`), soi Visual QA Sáng/Tối và đính kèm khối ảnh PNG `include_images`. |

**Tài nguyên MCP (5) & Prompt (3):**

| URI Tài nguyên | MIME Type | Mô tả |
| --- | --- | --- |
| `ve://templates` | `application/json` | Danh mục động toàn bộ **58** template có sẵn trong `examples/*.json`. |
| `ve://templates/{stem}` | `application/json` | Toàn bộ spec JSON của một template theo tên gốc (ví dụ `ve://templates/31-cloud-vpc-zones`). |
| `ve://strategies` | `text/markdown` | Hướng dẫn 13 chiến lược trực quan và mẫu chọn loại hình. |
| `ve://schema` | `application/schema+json` | JSON Schema chuẩn (`assets/spec.schema.json`) cho spec sơ đồ. |
| `ve://cheatsheet` | `text/markdown` | Bản tóm tắt quy trình vẽ, ma trận template và checklist trước khi render. |

| Prompt | Tham số | Mô tả |
| --- | --- | --- |
| `draw-figure` | `topic` (bắt buộc), `style`, `layout` | Lên kế hoạch, viết spec, tự sửa lỗi và render hình Excalidraw hoàn chỉnh. |
| `fresh-eyes-review` | `topic`, `spec_path` | Chạy đánh giá "mắt lạ" về cấu trúc và thị giác Sáng/Tối cho một hình. |
| `architecture-diff` | `base_ref`, `head_ref`, `source_path` | So sánh hai trạng thái kiến trúc thành sơ đồ diff tô màu và tóm tắt Markdown. |

## Màu là nghĩa

Mặc định nét `ink`, không tô nền.
Tối đa ba màu nhấn một hình: `err` cho thứ hỏng, `node` cho kết quả đúng, `l4` cho thứ đang được bàn tới, `warn` cho vùng bị ảnh hưởng, `hot` cho đường đi của một request.
`hatch` và `colorful` thì tô theo vai trò: mỗi vai trò một màu, không giới hạn số màu. Khối đỏ ở đó là vai trò bảo mật, nên thứ hỏng được vẽ bằng mũi tên đỏ nét đứt hoặc `cross`.
Màu chỉ nhận tên token, công cụ từ chối mã hex - nhờ vậy hình không bao giờ lệch palette và tự đảo đúng ở dark mode.

## Tool tự kiểm những gì

Lỗi cứng (`✗`): hộp bị Excalidraw phình vì chữ không vừa, chữ tràn khung, chữ nhỏ hơn 8px trên màn hình, màu không phải token, lỗi spec (báo đích danh element: thứ tự, `t`, `id`, đầu dòng chữ).
Nhắc nhẹ (`•`): mũi tên xuyên hộp, nhãn dài bằng mũi tên, đầu mũi tên trùng điểm xuất phát của mũi tên khác, hơn ba màu nhấn (với `hatch` và `colorful`: một màu cho hai vai trò), hình toàn hộp nối mũi tên, thành phần kỹ thuật bị vẽ thành hộp thường (hoặc `db` / actor `sequence` kỹ thuật thiếu phân loại hình khối), hình cao quá một màn hình hoặc rộng quá cột.
Nhiều nhắc nhẹ kèm luôn chỗ sửa: mũi tên xuyên hộp thì gợi ý `route`/`bend` cụ thể đã thử là thoát, chữ đè nhau thì gợi ý `y` mới, hình quá cao thì chỉ ra chỗ cắt đôi.
Đường đọc cũng được kiểm: khung giải thích đứng rời không nối với phần nó giải thích, số thứ tự ① ② ③ nhảy cóc, hình nhiều phần mà không đánh số (với chiến lược có thứ tự), mũi tên không ghi quan hệ (với tổng hợp kiến thức, vấn đề đời sống, ý tưởng), và chuỗi trông như payload tấn công (lỗi cứng với chiến lược `vulnerability`).
Chữ trong hình như `lỗi #1480` không bao giờ bị hiểu thành mã màu.
Còn hình có nói đúng chuyện hay không thì chỉ mắt người kiểm tra được - đó là bước 6, và `evals/` đo nó qua nhiều lần chạy.

## Bốn model vẽ cùng một bộ đề

Skill đã được bốn model (Sonnet 5.5, Opus 5.5, Fable 5.2, GLM 5.3) vẽ cùng tám đề - sequence có nhánh, swimlane nghiệp vụ, state lồng nhau, ER crow's foot, system design hai luồng, dải ô byte, ngưỡng và thời gian, trục thời gian.
Xem đủ 32 hình ở [trang so sánh](https://drawing-excalidraw-figures.vercel.app/#so-sanh), kèm số vòng render và kích thước từng hình.

## Cấu trúc repo

```
SKILL.md            bản dẫn gọn của skill (tối ưu progressive disclosure cho AI agent)
action.yml          composite GitHub Action tái sử dụng (PR Architecture Diff Bot & Docs Drift Gate)
pyproject.toml      gói PEP 621 cung cấp lệnh toàn cục `ve` và `ve-mcp` (hỗ trợ wheel Zero-Node)
.github/workflows/  CI (`tests.yml`) và workflow phát hành wheel Zero-Node + OIDC PyPI (`release.yml`)
ve_cli/             entry point CLI & MCP đã đóng gói (`ve_cli.cli`, `ve_cli.mcp`, trình nạp bundle Zero-Node)
configs/mcp/        mẫu cấu hình MCP sẵn dùng (Claude Desktop, Cursor, Antigravity, VS Code)
scripts/ve.py       CLI entrypoint & facade tương thích ngược trên kiến trúc module sạch:
                    ve_core.py (RenderContext, build_spec, gắn thẻ veId, macro cốt lõi), ve_components.py (21 nhóm hình, 414 preset, 294 logo),
                    ve_connectors.py + ve_routing.py (định tuyến A* vuông góc, SegmentTracker, bo góc, cầu nhảy, Excalidraw bindings), ve_layout.py (định vị tương đối, zone, tag tiêu đề),
                    ve_lint.py (kiểm hình học & đường đọc + Diagnostic có cấu trúc), ve_metrics.py (đo chữ chuẩn hoá & telemetry sơ đồ),
                    ve_render.py (render_spec, CLI hợp nhất gồm --config/--emit-dsl/--upgrade-dir/--interactive/--scan-html/--steps-apng/--steps-gif/--md-dialect, Playwright dual-page renderer),
                    ve_schema.py (JSON Schema validator cho 102 loại phần tử, radial/grid/astar/og/link/tooltip & 13 bảng màu WCAG), ve_autolayout.py (Auto-DAG theo cụm vùng, dag-auto, radial & grid),
                    ve_explain.py (`--explain`: một loại, khoá hoặc mục của tài liệu), ve_config.py (`ve.config.json`/`.verc.json`), ve_dsl.py (`.ve` DSL gọn & trình đọc YAML), ve_upgrade.py (đánh giá & báo cáo `--upgrade-dir`),
                    ve_extended.py (khối mở rộng: c4/k8s/cloudzone/uml/state/gantt/mindmap/bar/donut/brace/sticky/bubble/matrix/funnel/trace/sankey/wireframe),
                    ve_importers.py + ve_importers_infra.py + ve_importers_diagrams.py (13+1 bộ nhập: 9 loại Mermaid, Compose/SQL/K8s/GHA/Prisma/OpenAPI/Terraform/OTel/Excalidraw/Draw.io/DOT/DBML),
                    ve_autofix.py (Auto-Fix v2 sửa theo Diagnostic có cấu trúc), ve_daemon.py (daemon Chromium ấm),
                    ve_sync_md.py (đồng bộ tự động khối hình Markdown theo 5 chuẩn), ve_diff.py (sơ đồ diff kiến trúc & git),
                    ve_sync_layout.py (đồng bộ tọa độ hai chiều từ Excalidraw), ve_story.py (slide mở dần, HTML/PPTX/APNG/GIF & SVG động),
                    ve_explorer.py (SVG tương tác & trình khám phá HTML offline), ve_anim_export.py (bộ mã hoá APNG & GIF89a thuần stdlib),
                    ve_pptx.py (xuất PowerPoint `.pptx` OOXML thuần stdlib), ve_scanner.py (quét Repo sinh Living Architecture Pack & Explorer),
                    ve_pr_bot.py (CLI PR Architecture Diff Bot & Docs Drift Gate), ve_visual_qa.py (Visual QA pixel, diff ảnh đơn & thư mục),
                    ve_studio.py (Live Preview Studio v3: kéo dời, đổi cỡ, nối khối, inspector, hoàn tác/làm lại, Auto-Fix, import),
                    build_wheel_bundle.py (đóng gói & kiểm chứng wheel Zero-Node), mcp_server.py (Warm Multimodal MCP v3: 10 công cụ gồm import_source, Resources, Prompts)
engine/             engine render thật (Excalidraw + Playwright Chromium + hệ màu token + helper Iconify + bộ tìm bundle wheel)
.cache/             bundle Excalidraw cục bộ (`ve.bundle.js` gọn + `exca.bundle.js`) dựng qua `npm install && npm run bundle`
assets/             spec.schema.json + tech-logos.json (294 logo SVG công nghệ) + icons.json (188 icon vẽ tay) + font Nunito, Patrick Hand, IBM Plex Mono
references/         luật loại hình, catalog 22 miền / 21 nhóm hình, cú pháp spec & CLI, ngôn ngữ hình, checklist soi hình
examples/           58 template spec JSON (tất cả đều được soát schema và render trong test)
evals/              bộ đề đánh giá (gồm chấm ảnh PNG trực quan)
tests/              unit & integration test (engine, theme, compiler, schema, refactor, P4, P5, P6, P7, P8) + bộ golden/E2E Chromium
docs/               landing page, Interactive Gallery Playground (`#playground`), bộ so sánh bốn model, `github-action.md` và `design-notes.md`
```

## Tests

Chuẩn bị: `npm install && npm run bundle` và `pip install -r requirements.txt pytest` (riêng golden render cần `playwright install chromium`).
`python3 -m pytest` chạy các test nhanh (unit, integration) và các test chậm với Chromium: unit cho hệ màu (`engine/theme.py`), bundle/mask/icon engine (`engine/excalidraw.py`, `engine/icons.py`), trình biên dịch spec & cổng token (`scripts/ve_core.py`), hình khối ngữ nghĩa/preset/logo/sequence actor/semantic lint (`scripts/ve_components.py`, `scripts/build_logos.py`), đường nối/bo góc/tự giãn cổng/edge badge/Excalidraw bindings (`scripts/ve_connectors.py`), bố cục tương đối/auto-fit frame/zone/boundary/activation bar/swimlane preset (`scripts/ve_layout.py`), vá lỗi cốt lõi P1, JSON Schema/bảng màu/CLI DX P2 (`scripts/ve_schema.py`), cô lập `RenderContext`/`build_spec`/`render_spec` & đồng bộ tài liệu/gallery P3, Auto-DAG, khối mở rộng, Importers, Studio & MCP P4, bộ kiểm thử P5 gồm Auto-Fix, Warm Daemon, Markdown Auto-Sync, đóng gói `pipx`/`ve`/`ve-mcp`, 5 bộ nhập hạ tầng (`k8s`/`gha`/`prisma`/`openapi`/`terraform`), Architecture & Git Diff, Đồng bộ ngược Layout, Storytelling & SVG Animation, Interactive Gallery Playground (`tests/test_p5_*.py`), bộ kiểm thử P6 cho `dag-auto` & khoảng cách theo nhãn, tinh chỉnh tag tiêu đề & Auto-Fix v2, Quét Repo tự động, GitHub Action PR Bot (`action.yml` / `ve_pr_bot.py`), xuất PowerPoint `.pptx` gốc, Live Studio v3, kiểm định Pixel Visual QA & diff hồi quy, đóng gói wheel Zero-Node & release CI, và tích hợp hợp nhất CLI/MCP (`tests/test_p6_*.py`), bộ kiểm thử P7 cho gia cố bảo mật & bố cục cốt lõi, Warm Multimodal MCP v3 (`10` công cụ, `render_diagram` qua warm daemon, ảnh PNG base64 `include_images`, Resources & Prompts), neo dòng cho khối `code`, 5 khối mới (`matrix`/`funnel`/`trace`/`sankey`/`wireframe`), các template `35`..`44`, `ve_metrics.py` thuần stdlib, `Diagnostic` có cấu trúc trong `ve_lint.py`/`ve_autofix.py`, `--visual-diff-dir` hàng loạt và CI Visual QA Gate (`tests/test_p7_*.py`), cộng thêm bộ kiểm thử P8 Wave 2 cho cấu hình dự án (`ve_config.py`), `.ve` DSL gọn & trình đọc YAML (`ve_dsl.py`), công cụ đánh giá `--upgrade-dir` (`ve_upgrade.py`), 9 loại Mermaid + 5 bộ nhập mới (`otel`/`excalidraw`/`drawio`/`dot`/`dbml`), định tuyến A* vuông góc & bố cục DAG cụm vùng / `radial` / `grid` (`ve_routing.py`, `ve_autolayout.py`), SVG tương tác `link`/`tooltip` & HTML Explorer offline (`ve_explorer.py`), xuất APNG/GIF89a thuần Python (`ve_anim_export.py`), `--target og`, 5 chuẩn đồng bộ Markdown và tích hợp CLI/MCP đầy đủ (`tests/test_p8_*.py`), bên cạnh các bộ golden & E2E Chromium render thực tế cả **45 ví dụ** (soát `T.audit(svg) == []`, schema `.excalidraw` v2, thẻ `customData.veId`, toàn vẹn hai chiều `groupIds`/`boundElements`/`containerId`, seed tất định, logo SVG và kích thước PNG) kết hợp `--scale 2`, `--standalone-svg`, `--transparent` RGBA alpha, `--palette ocean`, `--svg-only`, `--json` và các bộ nhập `--from`.
Muốn bỏ bước render Chromium (~10 giây): `python3 -m pytest -m "not slow"`.
GitHub Actions chạy `unit-tests` nhanh, `golden-render` có cache và cổng CI Visual QA Gate (`@1x`/`@2x`) ở `.github/workflows/tests.yml`.

## Nguồn và giấy phép

- Thư viện [Excalidraw](https://excalidraw.com) và `@excalidraw/mermaid-to-excalidraw`: MIT.
- Icon trong `assets/`: xem `assets/ICONS-LICENSE.txt`.
- Nguồn các luật hình học và phong cách: `references/sources.md`.
- Bản chất mọi luật trong skill đều ghi kèm phép đo thật đã tiến hành trên corpus, không phải suy đoán.
