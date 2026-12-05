# drawing-excalidraw-figures

[English](README.md) · **Tiếng Việt**

<p align="center"><img src="docs/images/examples/11-sequence-light.png" alt="Hình sequence vẽ bằng skill" width="620"></p>

Biến một đoạn văn kỹ thuật, hay một ý tưởng còn thô mới chỉ có chữ, thành hình Excalidraw nét vẽ tay - không phải hàng hộp nối mũi tên, mà hình làm cho thời gian thành độ dài, dữ liệu thành ô có giá trị thật, giới hạn thành một đường kẻ.
Skill cho Claude Code, Codex CLI, hoặc agent nào đọc được SKILL.md: bạn đưa đoạn văn, agent viết spec JSON ngắn, chạy một lệnh, ra bốn file.

```
fig.excalidraw   cảnh gốc - kéo vào excalidraw.com để sửa tiếp
fig.svg          SVG tĩnh, màu theo token var(--token), chạy chế độ sáng lẫn tối
fig-light.png    bản xem trước ở cột đọc 666px, chế độ sáng
fig-dark.png     bản xem trước, chế độ tối
```

**Vì sao đáng dùng:**

- **Kéo chỉnh tay cực mượt & đồng bộ ngược về JSON** - `.excalidraw` mở trên excalidraw.com với toàn bộ khối phức hợp đã gom nhóm (`groupIds`), mũi tên neo dính hai chiều (`startBinding`/`endBinding`), seed tất định và thẻ `customData.veId`, kéo bất kỳ khối nào thì icon, chữ và dây nối chạy theo liền mạch — rồi chạy `--sync-layout` (hoặc kéo trực tiếp trong Live Studio v2) để ghi ngược tọa độ mới về spec JSON
- **Hai chế độ màu chuẩn, 3 phong cách vẽ & 5 bảng màu WCAG** - SVG tô theo token (có `--standalone-svg` khoanh vùng `svg[data-ve-fig]` tự đổi sáng/tối cho GitHub/Notion không làm bẩn `:root`), 3 phong cách `--style sketch | clean | blueprint`, 5 bảng màu `--palette default | warm | slate | ocean | pastel | <file.json>`, 4 khổ đích `--target article | docs | slide | wide`, `--scale 2` xuất PNG Retina sắc nét, và `--transparent` / `--frameless` cho slide/Figma
- **Tự bố trí Auto-DAG, đường nối thông minh & ký hiệu mở rộng** - không cần ghi tọa độ với bố cục phân tầng Sugiyama (`layout: "dag-lr" | "dag-tb"`), hoặc tinh chỉnh bằng định vị tương đối (`rightOf`/`below`/`centerY`), khung `frame`/`cloudzone` tự ôm con (`contains`, `zone`, `sub`), ranh giới `boundary`, phễu `callout`, bo góc `elbow`, đường vòng `u-top`/`u-bottom`, tự tránh vật cản `route: "auto"`, tự giãn cổng, `fanout`/`fanin`/`pair`/`double`, badge `step`/`protocol`, cầu nhảy `jump`, thanh activation `sequence`, `swimlane` ngang & dọc, cùng **12+ khối P4 mới**: `c4`, `k8s`, cloud zone hãng (AWS/GCP/Azure/K8s), `uml` 3 ngăn, `state` lồng nhau, `legend` có khung/icon, `brace` `{ }`, `sticky`, `bubble`, `gantt`, `mindmap`, biểu đồ `bar` ngang/chồng và `donut`
- **20 nhóm hình khối kỹ thuật theo vai trò & 194 logo công nghệ offline** - database vẽ hình trụ 3 đĩa (`db`), cache là thanh RAM kèm tia sét (`cache`), object storage là xô hình thang (`bucket`), queue là kênh mở hai đầu (`queue`), stream là ống chia partition (`pipe`), load balancer là lục giác chia tải (`gateway`), cùng tủ rack/GPU (`rack`), router/switch/tường gạch firewall/VPN (`net`), bộ tách/gom/lọc/webhook EIP (`eip`), Git/CI-CD/registry/feature flag (`repo`), data warehouse/lakehouse/BI (`lake`), blockchain/WAL/Merkle (`ledger`), K8s pod/fleet (`cluster`), event bus/WebSocket/ring buffer (`bus`) — với **258 preset `node` qua 17 miền** và sequence actor có hình dạng riêng
- **8 bộ nhập hạ tầng, Auto-Fix, Architecture Diff, Markdown Sync & Storytelling** - chuyển thẳng Mermaid, Docker Compose, SQL DDL, Kubernetes YAML, GitHub Actions, Prisma, OpenAPI/Swagger hoặc Terraform sang spec chuẩn (`--from ...`), tự động vá lỗi va chạm hình học (`--fix`), so sánh thay đổi kiến trúc giữa hai file hoặc nhánh git (`--diff` / `--diff-git`), tự đồng bộ hình trong tài liệu Markdown (`--sync-md`), và xuất bộ slide từng bước hoặc SVG có chuyển động (`--steps`, `--animate flow|pulse|steps`)
- **Warm Daemon, Live Studio v2, CLI `pipx` & MCP Server 6 công cụ** - cài lệnh toàn cục `ve` và `ve-mcp` bằng `pipx install -e .` (kèm sẵn cấu hình tại [`configs/mcp/`](configs/mcp/README.md)), giữ Chromium ấm render dưới 1 giây (`--daemon`), kéo chỉnh trực quan trong `--studio`, kiểm lỗi tức thì <0.2s không cần Chromium với `--dry-run` / `--strict` + `assets/spec.schema.json`, hoặc gọi `ve-mcp` qua stdio JSON-RPC 2.0 (`validate_spec`, `search_presets`, `import_source`, `render_diagram`, `autofix_spec`, `diff_diagrams`)
- **Offline hoàn toàn sau khi cài & Interactive Gallery** - engine, font, 194 logo SVG thương hiệu và 188 icon nét vẽ tay nằm sẵn trong repo; thử đổi trực tiếp phong cách, bảng màu và sáng/tối tại [Interactive Gallery Playground](https://drawing-excalidraw-figures.vercel.app/#playground)
- **Tool gác cổng** - chặn chữ tràn, mũi tên xuyên hộp, màu sai token và lỗi typo schema (`did you mean?`) ngay lúc render, đồng thời tự sửa phần lớn va chạm hình học bằng `--fix`; phần còn lại mắt bạn quyết định

Trải nghiệm đổi style, bảng màu và Sáng/Tối tức thì tại [Interactive Gallery Playground](https://drawing-excalidraw-figures.vercel.app/#playground), hoặc xem bốn model AI thi nhau vẽ cùng một đề: [32 hình, tám đề](https://drawing-excalidraw-figures.vercel.app/#so-sanh).

## Không chỉ cho kỹ thuật

Một pitch kinh doanh, một khái niệm cần giảng, một đoạn note rối lúc 2 giờ sáng, một quy trình nội bộ: ý nào cũng có hình dạng riêng.
Với ý tưởng thô, skill viết thêm một câu "ý này thực chất nói rằng...", liệt kê khái niệm, quan hệ và chỗ căng thẳng bằng đúng chữ của người viết, rồi chọn hình theo cấu trúc của ý: vòng nhân quả, ma trận 2x2, phễu, concept map, timeline, swimlane.
Nếu có người để hỏi, skill đưa bản nháp đầu tiên và hỏi "đúng ý bạn chưa?" trước khi trau chuốt.

<table>
<tr><td width="50%" valign="top"><a href="evals/ghi-chu-ca-nhan/prompt.md"><img src="docs/images/y-tuong/ghi-chu-light.png" alt="Note nghỉ việc vẽ thành timeline" width="380"></a><br><b>ghi chú cá nhân</b> (người đọc: chính người viết, đọc lại sau một tuần)<br>nghỉ việc sang startup: cái sợ thật là 5 năm ngồi yên, không phải 8 tháng tiền · <a href="evals/ghi-chu-ca-nhan/prompt.md">đề bài</a></td><td width="50%" valign="top"><a href="evals/giang-day-khai-niem/prompt.md"><img src="docs/images/y-tuong/giang-day-light.png" alt="Bướm công nghiệp vẽ thành bốn dải bướm đếm được" width="380"></a><br><b>giảng dạy khái niệm</b> (người đọc: học sinh gặp tiến hoá lần đầu)<br>bướm công nghiệp: không con nào đổi màu, tỷ lệ trong quần thể đổi · <a href="evals/giang-day-khai-niem/prompt.md">đề bài</a></td></tr>
<tr><td width="50%" valign="top"><a href="evals/quy-trinh-to-chuc/prompt.md"><img src="docs/images/y-tuong/quy-trinh-light.png" alt="Duyệt chi tiền qua swimlane ba vai" width="380"></a><br><b>quy trình tổ chức</b> (người đọc: nhân viên mới nộp đề nghị chi lần đầu)<br>duyệt chi tiền: trưởng nhóm, kế toán, ngưỡng 2 triệu và hoá đơn đỏ · <a href="evals/quy-trinh-to-chuc/prompt.md">đề bài</a></td><td width="50%" valign="top"><a href="evals/y-tuong-kinh-doanh/prompt.md"><img src="docs/images/y-tuong/kinh-doanh-light.png" alt="Giảm giá hay giữ giá: nhánh nào có vòng tự chạy" width="380"></a><br><b>ý tưởng kinh doanh</b> (người đọc: chủ quán cà phê trước cuộc họp về giá)<br>đối thủ bán rẻ 10 nghìn: giữ giá vì vòng khách quen tự chạy · <a href="evals/y-tuong-kinh-doanh/prompt.md">đề bài</a></td></tr>
</table>

Bốn đề trên nằm trong `evals/`, kết quả và bài học trong `references/lessons-from-runs.md`.
Đề `nguoi-moi-mat-khau-salt` đo thẳng việc người mới có hiểu hình không: giám khảo xem PNG, đóng vai phụ huynh chưa biết lập trình và trả lời ba câu hỏi chỉ từ hình.
Chạy có đối chứng (có skill và không skill, báo `Δ`) theo `evals/README.md`.

## Luật chịu lực

**Vẽ HÌNH DẠNG của ý tưởng, không vẽ danh sách thành phần.**
Một hàng hộp chữ nhật nối mũi tên chỉ nói "A gọi B" - điều một câu văn đã nói xong.
Hình tốt làm cho thời gian thành độ dài, dữ liệu thành ô có giá trị thật, giới hạn thành một đường kẻ, sự cố thành một nét đỏ.

Skill rút ra từ khoảng 600 hình Excalidraw thật của Hello Interview và bộ mẫu của chủ sở hữu:
không đoán, mọi luật đều có nguồn ghi trong `references/sources.md`.

## Quy trình sáu bước

1. Hỏi người đọc là ai và đã biết gì (người mới, dev, chuyên gia), liệt kê thuật ngữ cần giải thích ngay trong hình, chọn chế độ cô đọng hay giải thích cho người mới. Rồi viết đúng một câu: "Nhìn hình này, người đọc THẤY ... mà đoạn văn không cho thấy." Không viết được câu đó thì không vẽ.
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

Vài tiện ích đi kèm:

```bash
python3 scripts/ve.py --presets                              # xem 258 preset kỹ thuật qua 17 miền
python3 scripts/ve.py --icons                                # xem 194 logo công nghệ SVG + 188 icon nét vẽ tay
python3 scripts/ve.py spec.json --dry-run --strict           # kiểm tra schema + hình học tức thì (<0.2s, không mở Chromium)
python3 scripts/ve.py spec.json --fix --dry-run              # xem trước các chỉnh sửa tự động (đè hộp, tràn chữ, kẹt nhãn)
python3 scripts/ve.py spec.json --fix --fix-in-place         # áp dụng tự sửa hình học trực tiếp lên file spec
python3 scripts/ve.py --daemon-start && python3 scripts/ve.py spec.json --daemon   # daemon Chromium ấm render siêu nhanh
python3 scripts/ve.py spec.json --watch                      # giữ Chromium ấm & tự render lại mỗi khi lưu file
python3 scripts/ve.py spec.json --studio --port 4321         # Live Preview Studio v2 (SSE reload, kéo thả đồng bộ tọa độ, sửa JSON)
python3 scripts/ve.py spec.json --sync-layout spec.excalidraw --in-place           # đồng bộ tọa độ kéo tay trên Excalidraw về spec
python3 scripts/ve.py --sync-md README.md docs/*.md --assets-dir docs/img --check  # đồng bộ & kiểm trôi hình trong Markdown (CI)
python3 scripts/ve.py spec.json --open                       # render xong mở luôn hai PNG
python3 scripts/ve.py spec.json --style clean --target slide --palette ocean --scale 2 --transparent
python3 scripts/ve.py spec.json --style blueprint --frameless --standalone-svg --svg-only --json
python3 scripts/ve.py deploy.yaml --from k8s --out /tmp/fig  # 8 bộ nhập: mermaid|compose|sql|k8s|gha|prisma|openapi|terraform|auto
python3 scripts/ve.py schema.prisma --from prisma --emit-spec -                    # xuất thẳng spec JSON chuẩn ra stdout
python3 scripts/ve.py --diff v1.json v2.json --out /tmp/diff                       # sơ đồ so sánh kiến trúc tô màu thêm/xoá/sửa
python3 scripts/ve.py --diff-git main..HEAD:docker-compose.yml --diff-hide-unchanged --out /tmp/diff
python3 scripts/ve.py spec.json --steps --steps-dim --animate flow --out /tmp/deck # bộ slide mở dần từng bước + SVG động
ve-mcp                                                       # stdio JSON-RPC 2.0 MCP server (6 công cụ; mẫu tại configs/mcp/)
python3 scripts/ve.py a.json b.json --page bai.html \
    --title "Base64 cho người mới" --caption "Hai hình đọc liền nhau"   # nhiều hình một trang, .pdf cũng được
python3 scripts/ve.py spec.json --extract-labels en          # tách nhãn ra spec.en.labels.json để dịch
python3 scripts/ve.py spec.json --lang en                    # render bản tiếng Anh (spec-en-light.png...), spec giữ nguyên
python3 scripts/ve.py spec.json --source bai.md              # liệt kê số trong hình mà bài gốc không có
```

Thêm `"$schema": "../assets/spec.schema.json"` vào spec để editor tự gợi ý và báo typo trên toàn bộ 258 preset, 194 logo, 188 icon, 20 nhóm hình, zone, style và palette. Mã Python có thể gọi trực tiếp `ve.RenderContext`, `ve.build_spec(spec, ctx=...)`, và `ve.render_spec(spec, out_dir, ctx=...)` hoàn toàn độc lập không đụng biến toàn cục.

`"caption"` trong spec (câu của bước 1) được in dưới mỗi hình trên trang `--page` và được dịch cùng nhãn.

## 20 nhóm hình khối kỹ thuật & 194 logo công nghệ offline

Trong sơ đồ kiến trúc và system design, database, cache, object storage, message queue, stream, load balancer, router, CI/CD pipeline, data lakehouse hay Kubernetes pod không thể vẽ chung thành một hàng hộp chữ nhật giống hệt nhau.
Mọi thành phần giờ ánh xạ trực tiếp sang **20 nhóm hình khối vẽ tay phân biệt rõ ràng** (~65 biến thể hình dạng qua **17 miền**) kèm **194 logo thương hiệu SVG offline** (`assets/tech-logos.json`) hiển thị sắc nét ở cả chế độ sáng và tối — hỗ trợ luôn typed `sequence` actors (`preset`/`kind`/`icon`) và 3 chế độ `"iconStyle": "brand" | "vector" | "none"`.

<table>
<tr>
<td width="50%" valign="top"><a href="references/component-catalog.md"><img src="docs/images/components/core-12-light.png" alt="12 nhóm hình khối kỹ thuật cốt lõi: client, edge/LB, service, DB 3 tầng, RAM cache, S3 bucket, EIP queue, stream pipe, observability, AI" width="380"></a><br><b>12 nhóm cốt lõi (miền 1–9)</b><br><code>window</code> · <code>gateway</code> · <code>service</code> · <code>stack</code> · <code>db</code> (trụ 3 đĩa SQL, search, graph, vector, disk) · <code>cache</code> · <code>bucket</code> · <code>queue</code> · <code>pipe</code> · <code>cloud</code> · <code>monitor</code> · <code>ai</code></td>
<td width="50%" valign="top"><a href="references/component-catalog.md"><img src="docs/images/components/extended-8-light.png" alt="8 nhóm hình khối kỹ thuật mở rộng: rack/GPU, Cisco router/switch/firewall/VPN, EIP patterns, DevOps Git/CI-CD/registry/flag, data warehouse/lakehouse/BI, blockchain/WAL/Merkle, K8s pod/fleet, event bus/WebSocket/ring buffer" width="380"></a><br><b>8 nhóm mở rộng (miền 10–17)</b><br><code>rack</code> (server, GPU, VM, bastion) · <code>net</code> (router, switch, firewall, VPN, NAT) · <code>eip</code> (splitter, filter, wiretap, webhook) · <code>repo</code> (Git, CI/CD, registry, flag) · <code>lake</code> (warehouse, lakehouse, BI) · <code>ledger</code> (blockchain, WAL, Merkle) · <code>cluster</code> (pod, control plane, ASG) · <code>bus</code> (event bus, WebSocket, ring buffer)</td>
</tr>
</table>

Chỉ cần một dòng `{"t": "node", "preset": "..."}` để vẽ đúng hình khối, ký hiệu phân loại và logo công nghệ (`python3 scripts/ve.py --presets` liệt kê đủ **258 preset**; bảng tra cứu đầy đủ tại [references/component-catalog.md](references/component-catalog.md)):

```json
{"t":"node","preset":"nginx","id":"lb","x":0,"y":20}
{"t":"node","preset":"nestjs","id":"api","x":160,"y":24,"replicas":3,"color":"l4"}
{"t":"node","preset":"redis","id":"rd","x":360,"y":0,"sub":"TTL 60s"}
{"t":"node","preset":"postgres","id":"pg","x":360,"y":100,"text":"orders"}
```

## Ba mươi lăm loại hình có template sẵn

`examples/` chứa **35 template**: request flow, anatomy, byte cells, timeline, threshold, before/after, two views, ẩn dụ vật lý, failure branch, decision tree, sequence (kể cả `alt`/`opt`/`loop` và `33-sequence-activations`), state machine, ER table, hash ring, code evidence, layer lanes, progressive series, layer stack, curve, icon, swimlane, composite state, ER crow's foot, system two flows, vòng nhân quả, ma trận 2x2, phễu, concept map, flow giải thích từng bước, cộng thêm `31-cloud-vpc-zones` (khung VPC/subnet/DMZ tự ôm, boundary, phễu callout), `32-event-mesh-pipeline` (`fanout`/`fanin`/`pair`/`double`/cầu nhảy), và `34-clean-slide-blueprint` (bố cục slide `clean`, định vị tương đối, swimlane có preset).

Mỗi template là một spec JSON chạy được có sẵn `"strategy"` và nhãn tiếng Việt; `--extract-labels en` và `--lang en` render bản tiếng Anh mà không sửa spec.

### Auto-DAG, khối P4 mở rộng, bộ công cụ P5, Studio v2 & MCP

- **Bố cục Auto-DAG (`"layout": "dag-lr" | "dag-tb"`):** Chỉ cần liệt kê node, cạnh (`arrow`/`pair`/`fanout`/`fanin`) và vùng `contains` mà không cần ghi `x, y`; thuật toán Sugiyama tự cắt chu trình để xếp tầng, giảm cắt chéo, giãn khoảng cách zone và vòng cạnh ngược gọn gàng, vẫn cho ghim tay `x, y` hoặc dịch `dx`/`dy`.
- **Bộ khối P4 mở rộng:** `c4` (C4 person/system/container/component/external/boundary), `k8s` (Ingress/Service/Deployment/Pod/StatefulSet/PVC/Secret/ConfigMap/CronJob/Namespace), `cloudzone` (zone AWS/GCP/Azure/K8s gắn sẵn logo hãng), `uml` (hộp 3 ngăn Class/Interface/Abstract/Component), `state` (composite UML state có `entry`/`do`/`exit`), `swimlane` ngang (`dir: "horizontal"`), `legend` có khung & icon thật, `brace` `{ }`, `sticky`, `bubble`, `gantt`, `mindmap`, biểu đồ `bar` ngang/dọc/chồng và `donut`.
- **8 bộ Smart Importers (`--from mermaid|compose|sql|k8s|gha|prisma|openapi|terraform|auto`):** Bộ chuyển đổi thuần Python không phụ thuộc ngoài, biến Mermaid, Docker Compose, SQL DDL, Kubernetes YAML, GitHub Actions, Prisma schema, OpenAPI/Swagger và Terraform HCL/JSON thành spec JSON sạch chuẩn schema (xem thử bằng `--emit-spec out.json` hoặc `-`, hay render thẳng).
- **Auto-Fix (`--fix`), Architecture Diff (`--diff` / `--diff-git`) & Markdown Auto-Sync (`--sync-md`):** Tự động nới hộp chật, tách chồng lấn, dịch tọa độ âm và chỉnh nhãn mũi tên va chạm; so sánh hai spec/cấu hình hạ tầng hoặc hai commit git (`main..HEAD:file`) thành sơ đồ diff tô màu kèm bảng Markdown PR; và tự render/kiểm trôi mọi khối ```` ```ve ```` / ```` ```mermaid ```` trong Markdown (`--sync-md --check`).
- **Warm Daemon (`--daemon`), Đồng bộ ngược (`--sync-layout`), Storytelling (`--steps` / `--animate`) & Interactive Gallery:** Daemon Playwright thường trú qua socket cắt thời gian render lặp xuống dưới 1 giây; thẻ `customData.veId` cho phép `--sync-layout` và chế độ kéo thả của Live Studio v2 ghi ngược vị trí sửa tay về spec JSON; `--steps` và `--animate flow|pulse|steps` dựng bộ slide mở dần từng bước cùng SVG có hiệu ứng CSS; và [Interactive Gallery Playground](https://drawing-excalidraw-figures.vercel.app/#playground) trình diễn trực tiếp đủ 3 phong cách × 5 bảng màu × Sáng/Tối.
- **Đóng gói CLI (`ve` / `ve-mcp`) & MCP Server 6 công cụ:** Cài bằng `pipx install -e .` và chép mẫu từ [`configs/mcp/`](configs/mcp/README.md) cho Claude Desktop, Cursor, Antigravity hoặc VS Code để mở 6 công cụ `validate_spec`, `search_presets`, `import_source`, `render_diagram`, `autofix_spec` và `diff_diagrams` qua stdio JSON-RPC 2.0.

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

## Màu là nghĩa

Mặc định nét `ink`, không tô nền.
Tối đa ba màu nhấn một hình: `err` cho thứ hỏng, `node` cho kết quả đúng, `l4` cho thứ đang được bàn tới, `warn` cho vùng bị ảnh hưởng, `hot` cho đường đi của một request.
Màu chỉ nhận tên token, công cụ từ chối mã hex - nhờ vậy hình không bao giờ lệch palette và tự đảo đúng ở dark mode.

## Tool tự kiểm những gì

Lỗi cứng (`✗`): hộp bị Excalidraw phình vì chữ không vừa, chữ tràn khung, chữ nhỏ hơn 8px trên màn hình, màu không phải token, lỗi spec (báo đích danh element: thứ tự, `t`, `id`, đầu dòng chữ).
Nhắc nhẹ (`•`): mũi tên xuyên hộp, nhãn dài bằng mũi tên, đầu mũi tên trùng điểm xuất phát của mũi tên khác, hơn ba màu nhấn, hình toàn hộp nối mũi tên, thành phần kỹ thuật bị vẽ thành hộp thường (hoặc `db` / actor `sequence` kỹ thuật thiếu phân loại hình khối), hình cao quá một màn hình hoặc rộng quá cột.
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
pyproject.toml      gói PEP 621 cung cấp lệnh toàn cục `ve` và `ve-mcp` (`pipx install -e .`)
ve_cli/             entry point CLI & MCP đã đóng gói (`ve_cli.cli`, `ve_cli.mcp`)
configs/mcp/        mẫu cấu hình MCP sẵn dùng (Claude Desktop, Cursor, Antigravity, VS Code)
scripts/ve.py       CLI entrypoint & facade tương thích ngược trên kiến trúc module sạch:
                    ve_core.py (RenderContext, build_spec, gắn thẻ veId, macro cốt lõi), ve_components.py (20 nhóm hình, 258 preset, 194 logo),
                    ve_connectors.py (đường nối, bo góc, cầu nhảy, Excalidraw bindings), ve_layout.py (định vị tương đối & zone),
                    ve_lint.py (kiểm hình học & đường đọc), ve_render.py (render_spec, CLI hợp nhất, Playwright dual-page renderer),
                    ve_schema.py (JSON Schema validator & 5 bảng màu WCAG), ve_autolayout.py (động cơ Auto-DAG),
                    ve_extended.py (khối P4: c4/k8s/cloudzone/uml/state/gantt/mindmap/bar/donut/brace/sticky/bubble),
                    ve_importers.py + ve_importers_infra.py (8 bộ nhập: Mermaid/Compose/SQL/K8s/GHA/Prisma/OpenAPI/Terraform),
                    ve_autofix.py (tự sửa lỗi lint hình học), ve_daemon.py (daemon Chromium ấm),
                    ve_sync_md.py (đồng bộ tự động khối hình Markdown), ve_diff.py (sơ đồ diff kiến trúc & git),
                    ve_sync_layout.py (đồng bộ tọa độ hai chiều từ Excalidraw), ve_story.py (slide mở dần & SVG động),
                    ve_studio.py (Live Preview Studio v2 kéo thả), mcp_server.py (stdio JSON-RPC 2.0 MCP server 6 công cụ)
engine/             engine render thật (Excalidraw + Playwright Chromium + hệ màu token + helper Iconify)
.cache/             bundle Excalidraw cục bộ (`ve.bundle.js` gọn + `exca.bundle.js`) dựng qua `npm install && npm run bundle`
assets/             spec.schema.json + tech-logos.json (194 logo SVG công nghệ) + icons.json (188 icon vẽ tay) + font Nunito, Patrick Hand, IBM Plex Mono
references/         luật loại hình, catalog 17 miền / 20 nhóm hình, cú pháp spec & CLI, ngôn ngữ hình, checklist soi hình
examples/           35 template spec JSON (toàn bộ có schema & golden test)
evals/              bộ đề đánh giá (gồm chấm ảnh PNG trực quan)
tests/              unit & integration test (engine, theme, compiler, schema, refactor, P4, P5) + bộ golden/E2E Chromium
docs/               landing page, Interactive Gallery Playground (`#playground`), bộ so sánh bốn model và `design-notes.md`
```

## Tests

Chuẩn bị: `npm install && npm run bundle` và `pip install -r requirements.txt pytest` (riêng golden render cần `playwright install chromium`).
`python3 -m pytest` chạy **815 phép thử** (807 unit/integration test nhanh ~12 giây + 8 bộ E2E Chromium): unit cho hệ màu (`engine/theme.py`), bundle/mask/icon engine (`engine/excalidraw.py`, `engine/icons.py`), trình biên dịch spec & cổng token (`scripts/ve_core.py`), hình khối ngữ nghĩa/preset/logo/sequence actor/semantic lint (`scripts/ve_components.py`, `scripts/build_logos.py`), đường nối/bo góc/tự giãn cổng/edge badge/Excalidraw bindings (`scripts/ve_connectors.py`), bố cục tương đối/auto-fit frame/zone/boundary/activation bar/swimlane preset (`scripts/ve_layout.py`), vá lỗi cốt lõi P1, JSON Schema/bảng màu/CLI DX P2 (`scripts/ve_schema.py`), cô lập `RenderContext`/`build_spec`/`render_spec` & đồng bộ tài liệu/gallery P3, Auto-DAG, 12+ khối mở rộng, Importers, Studio & MCP P4 (`scripts/ve_autolayout.py`, `scripts/ve_extended.py`, `scripts/ve_importers.py`, `scripts/ve_studio.py`, `scripts/mcp_server.py`), cùng toàn bộ bộ kiểm thử P5 gồm Auto-Fix, Warm Daemon, Markdown Auto-Sync, đóng gói `pipx`/`ve`/`ve-mcp`, 5 bộ nhập hạ tầng (`k8s`/`gha`/`prisma`/`openapi`/`terraform`), Architecture & Git Diff, Đồng bộ ngược Layout & Studio v2, Storytelling & SVG Animation, Interactive Gallery Playground và tích hợp CLI/MCP hợp nhất (`tests/test_p5_*.py`), bên cạnh các bộ golden & E2E Chromium render thực tế cả **35 ví dụ** (soát `T.audit(svg) == []`, schema `.excalidraw` v2, thẻ `customData.veId`, toàn vẹn hai chiều `groupIds`/`boundElements`/`containerId`, seed tất định, logo SVG và kích thước PNG) kết hợp `--scale 2`, `--standalone-svg`, `--transparent` RGBA alpha, `--palette ocean`, `--svg-only`, `--json` và các bộ nhập `--from`.
Muốn bỏ bước render Chromium (~10 giây): `python3 -m pytest -m "not slow"`.
GitHub Actions chạy tách riêng 2 job `unit-tests` nhanh và `golden-render` có cache ở `.github/workflows/tests.yml`.

## Nguồn và giấy phép

- Thư viện [Excalidraw](https://excalidraw.com) và `@excalidraw/mermaid-to-excalidraw`: MIT.
- Icon trong `assets/`: xem `assets/ICONS-LICENSE.txt`.
- Nguồn các luật hình học và phong cách: `references/sources.md`.
- Bản chất mọi luật trong skill đều ghi kèm phép đo thật đã tiến hành trên corpus, không phải suy đoán.
