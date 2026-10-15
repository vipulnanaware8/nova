// Re-export the native module. On web, it will be resolved to NovaPhoneModule.web.ts
// and on native platforms to NovaPhoneModule.ts
export { default } from './src/NovaPhoneModule';
export * from './src/NovaPhone.types';
