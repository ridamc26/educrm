// One question, in plain words, in two languages. Saying no is as easy as saying yes.
import { $, fill, h } from "/dom.js";
import { open, token } from "/open.js";

const WORDS = {
  en: { other: "हिन्दी", ask: (n, p) => (p ? `May we contact ${n} about admission?` : "May we contact you about admission?"), who: (i, n, p) => (p ? `${n} asked ${i} about admission. ${n} is under 18, so the law needs a parent's or guardian's permission.` : `You asked ${i} about admission.`),
    rows: [["What we use", "Name, mobile number, email, city, programme and the messages you exchange with us"], ["What for", "Answering questions about admission, by phone, WhatsApp, SMS and email"], ["What we never do", "Sell the details, show adverts with them, or let staff see the full number"], ["How to stop", "Reply STOP to any message, or open this link again"], ["Your rights", "Ask for a copy, a correction or deletion by replying to any message. You can also complain to the Data Protection Board of India"]],
    adult: (n) => `I am ${n}'s parent or guardian, and I am 18 or older`, yes: "Yes, you may contact us", no: "No, please do not", done: { given: "Thank you. A counsellor will be in touch.", refused: "Understood. We will not contact you." }, change: "Change my answer", first: "Tick the box to confirm you are the parent or guardian." },
  hi: { other: "English", ask: (n, p) => (p ? `क्या हम प्रवेश के बारे में ${n} से संपर्क कर सकते हैं?` : "क्या हम प्रवेश के बारे में आपसे संपर्क कर सकते हैं?"), who: (i, n, p) => (p ? `${n} ने ${i} से प्रवेश के बारे में पूछा है। ${n} की उम्र 18 वर्ष से कम है, इसलिए कानून के अनुसार माता-पिता या अभिभावक की अनुमति ज़रूरी है।` : `आपने ${i} से प्रवेश के बारे में पूछा है।`),
    rows: [["हम क्या रखते हैं", "नाम, मोबाइल नंबर, ईमेल, शहर, कार्यक्रम और हमारे साथ हुए संदेश"], ["किस लिए", "फ़ोन, WhatsApp, SMS और ईमेल से प्रवेश के सवालों का जवाब देने के लिए"], ["हम यह कभी नहीं करते", "जानकारी बेचना, उससे विज्ञापन दिखाना, या कर्मचारियों को पूरा नंबर दिखाना"], ["कैसे रोकें", "किसी भी संदेश पर STOP लिखें, या यह लिंक फिर से खोलें"], ["आपके अधिकार", "किसी भी संदेश का जवाब देकर जानकारी की प्रति, सुधार या उसे मिटाने की माँग करें। आप भारतीय डेटा संरक्षण बोर्ड से शिकायत भी कर सकते हैं"]],
    adult: (n) => `मैं ${n} की माता, पिता या अभिभावक हूँ, और मेरी उम्र 18 वर्ष या उससे अधिक है`, yes: "हाँ, आप संपर्क कर सकते हैं", no: "नहीं, कृपया संपर्क न करें", done: { given: "धन्यवाद। हमारे काउंसलर आपसे संपर्क करेंगे।", refused: "ठीक है। हम आपसे संपर्क नहीं करेंगे।" }, change: "मेरा जवाब बदलें", first: "कृपया बॉक्स पर टिक करके बताएँ कि आप माता, पिता या अभिभावक हैं।" },
};
const page = $("#page");
let lang = "en", data;

function draw(answer = data.answered && WORDS.en.done[data.state] ? data.state : null) {
  const w = WORDS[lang], sure = h("input", { type: "checkbox" }), wrong = h("p", { class: "wrong", role: "alert" });
  document.documentElement.lang = lang;
  const send = async (agree) => {
    if (agree && data.parent && !sure.checked) { fill(wrong, w.first); sure.focus(); return; }
    try { await open(`/open/consent/${token()}/answer`, { agree }); draw(agree ? "given" : "refused"); } catch (error) { fill(wrong, error.message); }
  };
  fill(page, h("header", {}, h("b", {}, data.institute), h("button", { type: "button", class: "plain", lang: lang === "en" ? "hi" : "en", onclick: () => { lang = lang === "en" ? "hi" : "en"; draw(answer); } }, w.other)),
    answer ? [h("h1", {}, w.done[answer]), h("button", { type: "button", class: "plain", onclick: () => draw("") }, w.change)] : [h("h1", {}, w.ask(data.student, data.parent)), h("p", {}, w.who(data.institute, data.student, data.parent)), h("dl", {}, w.rows.map(([a, b]) => [h("dt", {}, a), h("dd", {}, b)])),
      data.parent && h("label", { class: "agree" }, sure, h("span", {}, w.adult(data.student))), wrong, h("div", { class: "answers" }, h("button", { type: "button", class: "button", onclick: () => send(true) }, w.yes), h("button", { type: "button", class: "button hollow", onclick: () => send(false) }, w.no))]);
}
try { data = await open(`/open/consent/${token()}`); draw(); } catch (error) { fill(page, h("h1", {}, "This link has ended"), h("p", {}, error.message)); }
