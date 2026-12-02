# قاموس بيانات v17.6 — الوصول للمرسل وللرسالة

مبني على تقرير «ما يمكن الحصول عليه قانونيًا من رسالة Telegram» وتقرير فحص `database.py` v17.5.
القاعدة: **لا تخمين** — القيمة غير المتاحة تبقى NULL أو `''`، وكل قيمة معها مصدرها (`source_kind`).

## 1) ما الذي يحدد نجاح الزرّين فعليًا

| الزر | يعتمد على | أين كان الضعف في v17.5 | ما يضيفه v17.6 |
|---|---|---|---|
| مراسلة بيوزرنيم | اسم مستخدم **نشط وصالح** | اسم واحد فقط في `sender_contacts.username`؛ لا تحقق شكلي ولا حالة نشاط | `sender_usernames` (كل الأسماء + نشط/أساسي/صالح) |
| مراسلة بلا يوزرنيم | أن يعرف تطبيق المشاهد المستخدم (access_hash مخزَّن عنده) | لا يُعرف أي مسار نجح/فشل؛ الذاكرة السلبية في RAM ضائعة عند إعادة التشغيل | `sender_route_health` (دائمة) + `sender_access.is_min` + `reachability` |
| جروب (رابط الرسالة) | يوزرنيم القروب أو `-100…`، `message_id`، `topic_id` | يوزرنيم القروب يعتمد على الحل الحي ثم `sources` فقط | `chat_profiles` + سلسلة `resolve_chat_username` + `chat_topics` |

## 2) الجداول الجديدة (5)

### `sender_usernames` — أسماء المستخدم (PK: user_id + username_lc)
| العمود | النوع | القيم / المعنى |
|---|---|---|
| user_id | BIGINT | معرف المرسل |
| username_lc / username | TEXT | الاسم صغير الحالة (مفتاح) / كما ورد |
| is_active | 0/1 | نشط الآن (Telethon `Username.active`) |
| is_editable | 0/1 | `Username.editable` (الأساسي قابل للتعديل) |
| is_primary | 0/1 | الاسم الأساسي النشط |
| shape_valid | 0/1 | يطابق `^[A-Za-z][A-Za-z0-9_]{4,31}$` |
| first_seen_at / last_seen_at / last_verified_at | epoch | الرؤية الأولى / الأخيرة / آخر تحقق API |
| source_kind / source_account | TEXT | مصدر القيمة / الحساب الذي رآها |

عند `complete=True` ما غاب عن القائمة يصبح `is_active=0` (لا يُحذف — يحفظ التاريخ).

### `sender_route_health` — صحة مسارات المراسلة (PK: sender_id + route)
| العمود | القيم / المعنى |
|---|---|
| route | `username` · `user_id` · `openmessage` · `callback` |
| ok_count / fail_count / consecutive_fail | عدادات |
| last_ok_at / last_fail_at | epoch |
| last_error_class | مثل `BUTTON_USER_INVALID` · `BUTTON_URL_INVALID` · `BUTTON_USER_PRIVACY_RESTRICTED` |
| blocked_until | epoch — يُضبط بعد **فشلين متتاليين** (افتراضي 6 ساعات) |

الغرض: تعلّم تجريبي لما ينجح فعلًا لكل مرسل، بدل افتراض أن مسارًا يعمل على كل الأجهزة.

### `chat_profiles` — البروفايل القانوني للمحادثة (PK: chat_id)
| العمود | القيم / المعنى |
|---|---|
| internal_id | `-1001234567890` ← `1234567890` (للروابط `t.me/c/`) أو NULL للقروب القديم |
| chat_kind | `basic_group` · `supergroup` · `forum` · `gigagroup` · `channel` · `unknown` |
| title / username / usernames_json | العنوان / الاسم العام الصالح / كل الأسماء (collectible) |
| is_public · is_forum · is_megagroup · is_broadcast · is_gigagroup · join_request | 0/1/NULL (NULL = غير معروف) |
| linked_chat_id · member_count | معرف المحادثة المرتبطة / العدد |
| invite_link · invite_checked_at | رابط دعوة معروف / وقت آخر فحص |
| message_link_capable | 1 إذا أمكن بناء رابط رسالة (يوزرنيم أو `-100…`) — القروب القديم = 0 |
| default_link_kind | `public` · `private` · `none` |
| source_kind / source_account / observed_at / updated_at | المصدر والتوقيت |

`sources` يبقى مرآة: `upsert_chat_profile` ينسخ إليه username/is_public/invite_link (تحديث فقط).

### `chat_access` — وصول كل حساب مرصود لكل محادثة (PK: chat_id + account_name)
| العمود | القيم / المعنى |
|---|---|
| access_hash | hash القناة/السوبرجروب لهذا الحساب |
| role | `creator` · `admin` · `member` · `left` · `banned` · `none` · `unknown` |
| is_member · can_read | 0/1/NULL |
| joined_at · last_verified_at | epoch |
| verify_status | `unknown` · `ok` · `min` · `not_found` · `privacy` · `forbidden` · `flood` · `error` |
| verify_error_class | اسم الخطأ كما ورد |

الغرض: معرفة أي حساب يستطيع جلب الرسالة/التحقق منها (`list_chat_accounts`).

### `chat_topics` — مواضيع المنتديات (PK: chat_id + topic_id)
| العمود | القيم |
|---|---|
| title · icon_emoji_id | العنوان / معرف الإيموجي |
| is_general | 1 عندما `topic_id = 1` (General لا يُضاف للرابط) |
| is_closed · is_hidden | 0/1/NULL |

## 3) أعمدة مضافة على جداول قائمة

**`sender_contacts`** — `sender_type` (`user|bot|channel|anonymous_admin|deleted|unknown`) · `sender_chat_id` · `reachability` (`username|resolvable|id_only|unreachable`) · `preferred_route` · `reachability_checked_at` · `primary_username_active` · `usernames_checked_at` · `first_seen_chat_id` · `access_hash_is_min` · `deleted_checked_at` · `profile_source_kind` · `profile_observed_at`

**`sender_access`** (hash لكل مرسل × حساب) — `is_min` · `is_contact` · `is_mutual_contact` · `source_kind` · `seen_in_chat_id` · `last_verified_at` · `verify_status` · `verify_error_class`

**`alerts`** — `sender_type` · `sender_chat_id` · `contact_route` · `contact_candidates_json` · `msg_link_kind` (`public|private|public_topic|private_topic|none`) · `msg_link_fallback` · `group_link_fallback` · `chat_kind` · `topic_title` · `link_builder_version`

**`alert_deliveries`** — `contact_route` · `contact_error_class` · `link_kind` · `link_used` (`primary|fallback|none`)

**`group_messages`** — `topic_id` · `thread_top_id` · `sender_chat_id` · `link_kind`

## 4) قواعد لا تُكسر

1. **access_hash من نوع min لا يستبدل صالحًا أبدًا** (`record_sender_access_detail`). نسخة min غير صالحة للحل ولا تُحسب في `reachability = resolvable`.
2. **لا رابط من رقم هاتف** — `t.me/+رقم` يتصادم مع روابط الدعوة. عمود `phone` القائم يبقى كما هو ولا يُوسَّع.
3. **المرسل المخفي** (`channel` / `anonymous_admin`) و**المحذوف**: لا زر مراسلة URL.
4. **القروب القديم** (بلا `-100`) لا يملك روابط رسائل: `message_link_capable = 0`.
5. **`usernames` الفارغ أو القصير** (< 5 أحرف) يُخزَّن بـ `shape_valid = 0` ويُستبعد من القراءة.
6. **لا IP ولا موقع** ولا أي حقل غير متاح في الحمولة. القيمة المجهولة = NULL.
7. `access_hash` ومعرفات المستخدمين حساسة: لا تُعرض في واجهة اللوحة ولا تُسجَّل في اللوغ. RLS مفعّل على الجداول الجديدة في `0008_link_access.sql`.
8. بيانات Telegram لا تُستخدم لتدريب نماذج AI/ML (شروط API).

## 5) نقاط الربط المطلوبة (قاعدة البيانات وحدها لا تحسّن الأزرار)

| أين | ماذا يُستدعى |
|---|---|
| `monitors.py` بعد حل المرسل | `record_sender_access_detail(sid, account, access_hash=…, is_min=user.min, is_contact=…, seen_in_chat_id=chat_id, verified=True)` |
| `monitors.py` عند أول رسالة من محادثة | `upsert_chat_profile(chat_id, title=…, username=…, usernames=…, is_megagroup=…, is_broadcast=…, is_forum=…, is_gigagroup=…, join_request=…, member_count=…)` |
| `monitors.py` للمنتديات | `upsert_chat_topic(chat_id, topic_id, title=…)` من `reply_to_top_id` |
| قبل بناء الأزرار | `get_contact_facts(sid)` ← `route_order` + `usernames` تُمرَّر إلى `contact_candidates` |
| قبل بناء رابط القروب | `resolve_chat_username(chat_id)` عندما يفشل الحل الحي |
| بعد الإرسال | `record_sender_route_outcome(sid, route, ok, error_class=…)` + `update_alert_link_context` + `update_alert_delivery_routes` |
| مهمة دورية يومية | `prune_link_access_v176()` |

`upsert_sender_contact` يعبّئ تلقائيًا (بلا تغيير في نقاط الاستدعاء): `sender_usernames` وأعمدة الهوية و`first_seen_chat_id`.

## 6) حدود يجب معرفتها

- `tg://user?id=` و`tg://openmessage?user_id=` يعتمدان على أن تطبيق **المشاهد** يعرف المستخدم. لا يضمنهما أي تخزين على جهة البوت. سلوك `openmessage` بين Android/iOS/Desktop لم أتحقق منه — لذلك أُضيف `sender_route_health` ليقيسه الإنتاج فعليًا.
- `is_contact` / `is_mutual_contact` / `access_hash` خاصة بالحساب الذي رآها (لهذا خُزّنت في `sender_access` لا في `sender_contacts`).
- `t.me/c/…` يفتح لأعضاء القروب فقط.
