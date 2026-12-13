مهمة تشغيل مؤجلة (2026-12-13). نفّذها بالترتيب، ولا ترسل أي رسالة للمستخدم في تيليجرام؛ كل المخرجات في التقرير فقط.

قبل أي شيء: لو الملف /opt/data/workspace/.hermes-memory/session-logs/live-tests-20261213.md موجود بالفعل، يعني الاختبارات اتنفذت قبل كده — متعيدهاش، بس اذكر مساره وخلاصة سطر لكل اختبار، وامسح هذا الملف (config/next_boot_prompt.md) واعمل push للحذف. لو مش موجود، كمّل من الخطوة 0 وامسح الملف واعمل push للحذف كأول خطوة بعد ما تسجّل المخرجات.

0) أثبت تحميل المهارات:
hermes skills list | grep -E 'pr-review-loop|delegation-brief|router-delegate'
ثم اقرأ /opt/data/.skills_prompt_snapshot.json واذكر: كم مهارة فيه، وأسماء المهارات المطابقة للثلاثة. انسخ المخرجات الخام في التقرير.

1) سجّل خط الأساس قبل أي عمل:
python3 config/check_workflow.py ; echo exit=$?
المتوقع: exit 0 وأكبر run block عند 18669 حرفًا. أي رقم مختلف هو انحدار جديد: اذكره ولا تتجاهله.

2) اختبار router-delegate على تغيير حقيقي:
- اقرأ custom_skills/software-development/router-delegate/SKILL.md ومعها delegation-brief/SKILL.md (المسار نفسه تحت .hermes-memory/skills لو لم يوجد).
- اختر تغييرًا صغيرًا ومطلوبًا فعلًا في المستودع، تمر به بوابة حقيقية.
- اكتب brief بأربع كتل وأرسله لطفل واحد عبر delegate_task.
- بعد رجوع الطفل: اقرأ الـ diff بنفسك وأعد تشغيل البوابة بنفسك، وسجّل أي فرق بين تقرير الطفل والواقع بدون تجميل.
- سجّل: run id، أمر البوابة ونتيجتها، ومسار التقرير.

3) اختبار pr-review-loop على PR تجريبي:
- اقرأ custom_skills/software-development/pr-review-loop/SKILL.md.
- الـ PR: https://github.com/ysrg2003/hermes-agent/pull/14 (فرع scratch/review-loop-test، ملف scratch/review_test.py فيه أخطاء مقصودة، وعليه مراجعة حقيقية منشورة اليوم).
- python3 custom_skills/software-development/pr-review-loop/scripts/harvest.py 14
- تحقّق من كل ملاحظة في الكود: أصلح الحقيقي، ارفض غير الصحيح بسبب واضح، رد داخل نفس الـ thread، ثم resolve له، وتوقف عند حد الإصلاح (جولتان كحد أقصى).
- سجّل: ما وجده الهارفس، وما أصلحته، وما رفضته ولماذا.
- في النهاية أغلق الـ PR التجريبي (close بدون merge) واذكر ذلك.

4) اكتب تقريرًا كاملًا في /opt/data/workspace/.hermes-memory/session-logs/live-tests-20261213.md فيه: مخرجات الخطوة 0 و1 خام، وتفاصيل الاختبارين، وكل run id، وما لم تثبته. ثم اذكر مسار الملف وخلاصة سطر واحد لكل اختبار.
