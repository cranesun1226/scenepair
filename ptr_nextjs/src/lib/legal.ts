import content from "./legal-content.json";
export const legalContent = content;
export type LegalState = {
  required: string[];
  analytics_consent: boolean;
  analytics_allowed: boolean;
};
export type SignupDocument = "terms" | "age";
export const missingSignupDocuments = (required: string[]): SignupDocument[] =>
  (["age", "terms"] as const).filter((key) => required.includes(key));
export const signupAcceptances = (documents: readonly SignupDocument[] = ["terms", "age"]) =>
  Object.fromEntries(
    documents.map((key) => {
      const document = content.documents[key];
      return [key, { version: document.version, hash: document.hash, accepted: true }];
    }),
  );
export const purchaseConfirmation = () => ({
  version: content.documents.purchase.version,
  hash: content.documents.purchase.hash,
  immediate_supply: true,
});
