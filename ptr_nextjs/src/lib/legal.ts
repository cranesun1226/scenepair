import content from "./legal-content.json";
export const legalContent = content;
export type LegalState = { required: string[]; analytics_consent: boolean; analytics_allowed: boolean };
export const signupAcceptances = () => Object.fromEntries(["terms", "age"].map(key => {
  const document = content.documents[key as "terms" | "age"];
  return [key, { version: document.version, hash: document.hash, accepted: true }];
}));
export const purchaseConfirmation = () => ({ version: content.documents.purchase.version, hash: content.documents.purchase.hash, immediate_supply: true });
