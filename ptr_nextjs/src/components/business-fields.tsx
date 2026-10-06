import { useId, useState } from "react";
import type { ApplicationErrors, BusinessApplication } from "@/lib/safety";

export function BusinessFields({
  value,
  onChange,
  busy,
  errors = {},
}: {
  value: BusinessApplication;
  onChange: (value: BusinessApplication) => void;
  busy: boolean;
  errors?: ApplicationErrors;
}) {
  const prefix = useId();
  const [invalid, setInvalid] = useState<ApplicationErrors>({});
  const fields = [
    {
      key: "registration_number",
      label: "사업자등록번호",
      autoComplete: "off",
      max: 12,
      placeholder: "000-00-00000",
      type: "text",
    },
    {
      key: "registered_representative",
      label: "등록상 대표자",
      autoComplete: "off",
      max: 80,
      placeholder: "사업자등록증의 대표자 이름",
      type: "text",
    },
    {
      key: "name",
      label: "광고주명",
      autoComplete: "organization",
      max: 120,
      placeholder: "광고주 또는 브랜드 이름",
      type: "text",
    },
    {
      key: "representative",
      label: "담당자 이름",
      autoComplete: "name",
      max: 80,
      placeholder: "협업을 담당하시는 분",
      type: "text",
    },
    {
      key: "website",
      label: "광고주 사이트",
      autoComplete: "url",
      max: 200,
      placeholder: "https://company.co.kr",
      type: "url",
    },
    {
      key: "contact_phone",
      label: "담당자 전화번호",
      autoComplete: "tel",
      max: 16,
      placeholder: "010-1234-5678",
      type: "tel",
    },
  ] as const;
  return (
    <fieldset className="enrollment-fieldset">
      <legend>
        광고주 정보 <small>모든 항목 필수</small>
      </legend>
      <div className="form-grid">
        {fields.map((field) => {
          const id = `${prefix}-${field.key}`;
          const error = errors[field.key] || invalid[field.key];
          return (
            <label
              className={
                field.key === "website" || field.key === "contact_phone" ? "full-width" : ""
              }
              key={field.key}
              htmlFor={id}
            >
              {field.label}
              <input
                id={id}
                aria-label={field.label}
                name={field.key}
                required
                type={field.type}
                autoComplete={field.autoComplete}
                maxLength={field.max}
                value={value[field.key] || ""}
                disabled={busy}
                placeholder={field.placeholder}
                aria-invalid={Boolean(error)}
                aria-describedby={
                  error ? `${id}-error` : field.key === "contact_phone" ? `${id}-hint` : undefined
                }
                onInvalid={(event) => {
                  event.preventDefault();
                  setInvalid((current) => ({
                    ...current,
                    [field.key]:
                      field.type === "url"
                        ? "https://로 시작하는 사이트 주소를 입력해 주세요."
                        : `${field.label} 항목을 입력해 주세요.`,
                  }));
                  const first =
                    event.currentTarget.form?.querySelector<HTMLInputElement>("input:invalid");
                  if (first?.type !== "file") first?.focus();
                }}
                onChange={(e) => {
                  setInvalid((current) => ({ ...current, [field.key]: undefined }));
                  onChange({ ...value, [field.key]: e.target.value });
                }}
              />
              {error ? (
                <span id={`${id}-error`} className="field-error">
                  {error}
                </span>
              ) : field.key === "contact_phone" ? (
                <small id={`${id}-hint`} className="field-hint">
                  등록한 담당자 번호로 운영진이 연락드립니다.
                </small>
              ) : null}
            </label>
          );
        })}
      </div>
    </fieldset>
  );
}
