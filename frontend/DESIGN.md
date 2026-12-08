# Agen Mini design system

Reference direction: OpenAI editorial restraint, Apple spacing and system type, Linear dark surface hierarchy. This is a working application: keep task states, model choices and logs useful rather than copying a marketing homepage.

## Foundation

- System font only. Body 15-16px / 1.6-1.8; compact metadata 11-13px; headings 29-34px at weight 500. Avoid 700+ display type.
- Light canvas white, sidebar #f8f8f9, text #202124, secondary #696b73. Dark canvas #101113, panels #191a1d, text #eeeeef, secondary #a0a3ac. Tokens live in theme.css, including furniture and studio surfaces.
- Spacing: 8 / 12 / 16 / 24 / 32px. Reading columns 760px, admin content up to 1120px. Cards 16px, fields 10px, action buttons pill shaped. Hairline borders rather than shadows; only dialogs and composer use slight elevation.
- One visually primary action per section. Secondary actions outlined; utility buttons quiet. Colour is reserved for meaningful states and characters. No decorative gradients, remote fonts or assets, UI framework, game engine or canvas loop.

## Hierarchy

Four sidebar destinations: Chat, Workspace, Koneksi, Pengaturan. Each non-chat page has labelled tabs and exactly one visible feature panel. Move original DOM nodes once at startup; never clone forms or replace their contents on tab switches. Keep drafts, scroll positions, IDs, handlers and API contracts.

Workspace: Grup tim, Tugas, Tim bot, Jadwal. Tugas includes activity, approvals, costs and learning discussions. Connections: AI & model, Akun layanan, MCP. Settings: Umum, Skill, Ingatan, Update, Diagnostik. Advanced settings use native details/summary, not a separate modal.

Tabs expose tablist/tab/tabpanel roles, aria-selected and aria-controls. Arrow keys, Home and End move focus and select a tab. Mobile tabs can scroll inside their own strip; the page must never scroll horizontally. Offscreen drawers are inert; Escape and outside click close them, and keyboard focus stays within an open drawer.

## Private and group chat

Chat uses one reading column, a compact model selector and a clearly visible composer. Keep streaming/tool status, attachments, errors, approvals and history available. The mobile model action uses a labelled check icon to leave room for the dropdowns.

Group chat is one shared transcript. Show each author's name, addressed member, message and server-reported status as text. Preserve the reader's position and unsent draft on refresh; poll only while the group is visible. Keep private history, tasks and learning discussions separate.

Animations use CSS transform/opacity and pause when hidden. Preserve the motion switch and prefers-reduced-motion. Text must still communicate the true status without motion. Never fabricate work, completion or download percentages.

## Verification

Check desktop 1024/1280/1440 and mobile 320/390/430, both themes, keyboard tabs/drawer, drafts, bot settings, history and dialog bounds. Send a group message, switch to private chat, then revisit the group after reload. Test actual API-loaded pages in the browser, not only static HTML. Distinguish preview/fixture validation from live VPS/provider/model validation. Data, tokens and models must remain untouched by visual updates.
