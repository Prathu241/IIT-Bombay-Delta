import base64
import json

import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from ocr import reserve

LANGUAGES = {"en": "en-IN", "hi": "hi-IN", "kn": "kn-IN", "ta": "ta-IN",
             "te": "te-IN", "mr": "mr-IN", "bn": "bn-IN"}
ISSUES = {
    "name": "Some names differ. Compare the originals and ask the issuing office how to correct the record.",
    "dob": "Birth dates need review. Compare the originals and ask the issuing office how to correct the record.",
    "issue": "The income certificate date needs review. Check the scheme’s validity rule and request a fresh certificate if needed.",
    "parent": "A parent’s name needs review. Compare the originals and ask the issuing office how to correct the record.",
}
LOCAL = {
    "hi": ("जाँची गई जानकारी में कोई अंतर नहीं मिला।", "{n} समस्याओं की समीक्षा करें।", "मूल दस्तावेज़ों की तुलना करें और सुधार के लिए जारी करने वाले कार्यालय से संपर्क करें।"),
    "kn": ("ಪರಿಶೀಲಿಸಿದ ಮಾಹಿತಿಯಲ್ಲಿ ಯಾವುದೇ ವ್ಯತ್ಯಾಸ ಕಂಡುಬಂದಿಲ್ಲ.", "{n} ಸಮಸ್ಯೆಗಳನ್ನು ಪರಿಶೀಲಿಸಿ.", "ಮೂಲ ದಾಖಲೆಗಳನ್ನು ಹೋಲಿಸಿ ಮತ್ತು ತಿದ್ದುಪಡಿಗಾಗಿ ನೀಡಿದ ಕಚೇರಿಯನ್ನು ಸಂಪರ್ಕಿಸಿ."),
    "ta": ("சரிபார்த்த தகவலில் வேறுபாடு இல்லை.", "{n} சிக்கல்களைச் சரிபார்க்கவும்.", "அசல் ஆவணங்களை ஒப்பிட்டு, திருத்தம் செய்ய வழங்கிய அலுவலகத்தை அணுகவும்."),
    "te": ("పరిశీలించిన వివరాల్లో తేడా కనిపించలేదు.", "{n} సమస్యలను పరిశీలించండి.", "అసలు పత్రాలను పోల్చి, సవరణ కోసం జారీ చేసిన కార్యాలయాన్ని సంప్రదించండి."),
    "mr": ("तपासलेल्या माहितीत विसंगती आढळली नाही.", "{n} समस्या तपासा.", "मूळ कागदपत्रांची तुलना करा आणि दुरुस्तीसाठी जारी करणाऱ्या कार्यालयाशी संपर्क साधा."),
    "bn": ("পরীক্ষা করা তথ্যে কোনো অমিল পাওয়া যায়নি।", "{n}টি সমস্যা পর্যালোচনা করুন।", "মূল নথিগুলি মিলিয়ে দেখুন এবং সংশোধনের জন্য যে দপ্তর নথি দিয়েছে সেখানে যোগাযোগ করুন।"),
}


def speak(event):
    try:
        payload = json.loads(event.get("body") or "{}")
        lang = payload["language"]
        count = payload["count"]
        keys = payload["issues"]
        if lang not in LANGUAGES or type(count) is not int or not 0 <= count <= 28:
            raise ValueError
        if not isinstance(keys, list) or len(keys) > 4 or any(k not in ISSUES for k in keys):
            raise ValueError
    except (ValueError, KeyError, TypeError):
        return {"error": "Choose a supported language and check your documents first."}, 400
    title = ("No mismatches found in the fields checked." if count == 0 else
             "One issue to review." if count == 1 else f"{count} issues to review.")
    text = " ".join([title, *(ISSUES[key] for key in dict.fromkeys(keys))])
    translated = text
    note = None
    config = Config(connect_timeout=2, read_timeout=5, retries={"total_max_attempts": 1})
    try:
        reserve(feature="audio", limit=100)
        cloud = True
    except (BotoCoreError, ClientError):
        cloud = False
    if lang != "en":
        try:
            if not cloud:
                raise ValueError("Daily cloud limit")
            translated = boto3.client("translate", config=config).translate_text(
                Text=text, SourceLanguageCode="en", TargetLanguageCode=lang)["TranslatedText"]
        except (BotoCoreError, ClientError, ValueError):
            clear, review, fix = LOCAL[lang]
            translated = clear if count == 0 else review.format(n=count) + " " + fix
            note = "Showing the built-in translated summary."
    result = {"text": translated, "locale": LANGUAGES[lang], "mode": "browser"}
    if note:
        result["note"] = note
    if cloud and lang in {"en", "hi"}:
        try:
            audio = boto3.client("polly", config=config).synthesize_speech(
                Text=translated, OutputFormat="mp3", VoiceId="Aditi",
                LanguageCode=LANGUAGES[lang], Engine="standard")["AudioStream"]
            try:
                result.update(mode="polly", audio=base64.b64encode(audio.read()).decode("ascii"))
            finally:
                audio.close()
        except (BotoCoreError, ClientError):
            result["note"] = "Cloud audio is unavailable. Trying the browser voice."
    return result, 200
