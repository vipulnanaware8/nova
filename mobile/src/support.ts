// Store-listing facts the app needs at runtime (Google Play policies: AI-content reporting, account deletion,
// privacy policy). The pages are on the Nova website (Firebase Hosting).
import Constants from 'expo-constants';

export const SUPPORT_EMAIL = 'vipulnanaware8@gmail.com';
export const SITE = 'https://nova-assistant-1014430.web.app';
export const PRIVACY_URL = `${SITE}/privacy.html`;
export const DELETE_ACCOUNT_URL = `${SITE}/delete-account.html`;

/** The Google Play build has no Gmail, SMS or calls (see app.config.js and PhoneTools.kt). */
export const isPlayBuild = Constants.expoConfig?.extra?.flavor === 'play';

/** Report an AI answer (Play's AI-generated content policy): opens an email with the answer quoted. */
export function reportUrl(answer: string, question = ''): string {
  const body = `I'm reporting this Nova answer as offensive, harmful or wrong.\n\nQuestion: ${question.slice(0, 500)}\n\nAnswer: ${answer.slice(0, 1500)}\n\nWhat's wrong:\n`;
  return `mailto:${SUPPORT_EMAIL}?subject=${encodeURIComponent('Nova: report an answer')}&body=${encodeURIComponent(body)}`;
}
