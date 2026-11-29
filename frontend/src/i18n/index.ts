import i18n from "i18next";
import { initReactI18next } from "react-i18next";
import en from "./en.json";

// İlk sürüm İngilizce (doküman Bölüm 3). Türkçe eklemek için tr.json oluşturup resources'a ekleyin.
void i18n.use(initReactI18next).init({
  resources: { en: { translation: en } },
  lng: "en",
  fallbackLng: "en",
  interpolation: { escapeValue: false },
});

export default i18n;
