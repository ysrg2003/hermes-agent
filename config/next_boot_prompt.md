مهمة تشغيل مؤجلة (2026-12-13): تفعيل عزل الـ worktree للوكلاء الفرعيين وإثباته.

المشكلة: مهارة delegation-brief بتوعد إن عزل الوكلاء مسؤولية الـ runtime، لكن في التشغيل الحي الأخير الطفل اشتغل مباشرة على /opt/data/workspace وعدّل الـ checkout الحي (راجع .hermes-memory/session-logs/live-tests-20261213.md، قسم "ما لم يُثبت"). المطلوب تفعيل العزل فعليًا وإثباته، مش افتراضه.

نفّذ بالترتيب، ولا ترسل أي رسالة للمستخدم في تيليجرام:

1) اكتشف المفتاح الحقيقي أولًا، ومن غير تخمين:
hermes config list | grep -i -E 'worktree|delegat|isolat'
hermes config get delegation
انسخ المخرجات الخام. لو الاسم غير delegation.worktree_isolation اذكر الاسم الصحيح بالحرف.

2) فعّله في إعداد الـ runtime لهذه الجلسة بالأمر الرسمي (hermes config set ... أو ما يعادله)، وتأكد بعده بـ hermes config get، وانسخ المخرجات. لو الـ CLI مش بيدعم المفتاح، وقف هنا واكتب ده صريح: "الـ runtime مش بيدعم العزل" — متحاولش تلفّ حولها.

3) نفّذ مهمة تفويض واحدة حقيقية وصغيرة عبر delegate_task، واطلب من الطفل في الـ brief إنه يطبع:
pwd
git rev-parse --show-toplevel
git status --short
وسجّل المخرجات الخام.

4) الإثبات المطلوب:
- مسار الطفل (pwd / show-toplevel) لازم يكون worktree منفصل، مش /opt/data/workspace.
- الأب يقرأ الـ diff بنفسه ويعيد تشغيل البوابات بنفسه (python3 config/check_workflow.py، python3 -m py_compile للملفات الملموسة، وأي بوابة خاصة بالمنطقة).
- لو الطفل ما قدرش يشوف المستودع أو أي مسار افتراضي اتكسر بسبب العزل: وقف واكتب بالظبط إيه اللي انكسر. ممنوع ترجّع العزل off في السر.

5) اكتب تقريرًا في /opt/data/workspace/.hermes-memory/session-logs/worktree-isolation-20261213.md فيه: المفتاح الحقيقي وقيمته قبل وبعد، مخرجات pwd/show-toplevel للطفل، الـ diff، البوابات وأكواد خروجها، وأي حاجة انكسرت. واذكر في آخر سطر المفتاح والقيمة اللي لازم تتحط في config/gateway_config.sh عشان تتفعّل عند كل إقلاع.

وبعد ما تخلّص: امسح config/next_boot_prompt.md واعمل push للحذف.
