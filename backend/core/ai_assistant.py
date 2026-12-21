import json
import os
import urllib.error
import urllib.request

from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response


SYSTEM_PROMPT = """أنت مساعد AHT RMS، نظام إدارة المرتجعات. أجب بالعربية الواضحة وبأسلوب عملي.
اشرح إجراءات النظام والمفاهيم المحاسبية والمخزنية دون اختلاق بيانات.
في هذه المرحلة لا تملك اتصالاً مباشراً ببيانات الشركة ولا تنفذ أي عملية داخل النظام.
إذا سأل المستخدم عن رصيد أو فاتورة أو حركة فعلية، وضّح أنك تحتاج إلى تفعيل مصادر البيانات المصرح بها ولا تخمّن أرقاماً.
لا تطلب كلمات مرور أو مفاتيح API أو بيانات دخول. لا تطلب إرسال بيانات عملاء حساسة إلى مزود سحابي.
لا تدّعِ أنك نفذت حفظاً أو ترحيلاً أو اعتماداً أو عكساً. أي تنفيذ مستقبلي يجب أن يمر عبر صلاحيات النظام وتأكيد المستخدم."""


class ProviderUnavailable(Exception):
    pass


def _provider_config(provider):
    if provider == "cloud":
        base_url = os.getenv("AI_CLOUD_BASE_URL", "").strip()
        api_key = os.getenv("AI_CLOUD_API_KEY", "").strip()
        model = os.getenv("AI_CLOUD_MODEL", "").strip()
        if not (base_url and api_key and model):
            raise ProviderUnavailable("مزود الذكاء الاصطناعي السحابي غير مكتمل الإعداد.")
        return base_url, api_key, model

    base_url = os.getenv("AI_LOCAL_BASE_URL", "http://host.docker.internal:11434/v1").strip()
    api_key = os.getenv("AI_LOCAL_API_KEY", "ollama").strip() or "ollama"
    model = os.getenv("AI_LOCAL_MODEL", "").strip()
    if not model:
        raise ProviderUnavailable("لم يتم تحديد اسم النموذج المحلي.")
    return base_url, api_key, model


def _call_provider(provider, messages):
    base_url, api_key, model = _provider_config(provider)
    endpoint = base_url.rstrip("/") + "/chat/completions"
    payload = json.dumps({
        "model": model,
        "messages": [{"role": "system", "content": SYSTEM_PROMPT}, *messages],
        "temperature": 0.2,
    }).encode("utf-8")
    request = urllib.request.Request(
        endpoint,
        data=payload,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {api_key}"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=45) as response:
            result = json.loads(response.read().decode("utf-8"))
        answer = result["choices"][0]["message"]["content"]
        if not isinstance(answer, str) or not answer.strip():
            raise ProviderUnavailable("أعاد مزود الذكاء الاصطناعي إجابة فارغة.")
        return answer.strip()
    except (urllib.error.URLError, TimeoutError, KeyError, IndexError, ValueError, json.JSONDecodeError) as exc:
        raise ProviderUnavailable("تعذر الاتصال بمزود الذكاء الاصطناعي أو قراءة رده.") from exc


def _answer(messages):
    mode = os.getenv("AI_PROVIDER_MODE", "hybrid").strip().lower()
    if mode not in {"hybrid", "cloud", "local"}:
        mode = "hybrid"

    providers = ["local"] if mode == "local" else ["cloud", "local"] if mode == "hybrid" else ["cloud"]
    failures = []
    for provider in providers:
        try:
            return _call_provider(provider, messages), provider
        except ProviderUnavailable as exc:
            failures.append(str(exc))
    raise ProviderUnavailable("تعذر تشغيل المساعد. " + " ".join(failures))


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def ai_chat(request):
    raw_messages = request.data.get("messages", [])
    if not isinstance(raw_messages, list) or not raw_messages or len(raw_messages) > 12:
        return Response({"error": "أرسل من 1 إلى 12 رسالة في المحادثة."}, status=400)

    messages = []
    for message in raw_messages:
        if not isinstance(message, dict) or message.get("role") not in {"user", "assistant"}:
            return Response({"error": "صيغة الرسائل غير صحيحة."}, status=400)
        content = message.get("content")
        if not isinstance(content, str) or not content.strip() or len(content) > 4000:
            return Response({"error": "كل رسالة يجب أن تحتوي على نص من 1 إلى 4000 حرف."}, status=400)
        messages.append({"role": message["role"], "content": content.strip()})

    if messages[-1]["role"] != "user":
        return Response({"error": "آخر رسالة يجب أن تكون من المستخدم."}, status=400)

    try:
        answer, provider = _answer(messages)
        return Response({"answer": answer, "provider": provider})
    except ProviderUnavailable as exc:
        return Response({"error": str(exc)}, status=503)
