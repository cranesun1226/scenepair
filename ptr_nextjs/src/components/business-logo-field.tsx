"use client";

import { useEffect, useId, useRef, useState } from "react";

/** Brand image only: this does not certify identity, affiliation or ownership. */
export function BusinessLogoField({
  file,
  authority,
  onFile,
  onAuthority,
  busy,
}: {
  file: File | null;
  authority: boolean;
  onFile: (file: File | null) => void;
  onAuthority: (value: boolean) => void;
  busy?: boolean;
}) {
  const [preview, setPreview] = useState("");
  const [error, setError] = useState("");
  const [authorityError, setAuthorityError] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const choose = useRef<HTMLButtonElement>(null);
  const id = useId();
  useEffect(() => {
    if (!file) {
      setPreview("");
      return;
    }
    const url = URL.createObjectURL(file);
    setPreview(url);
    return () => URL.revokeObjectURL(url);
  }, [file]);
  return (
    <fieldset className="enrollment-fieldset">
      <legend>기업 로고 (필수)</legend>
      <div className="business-logo-upload">
        <div className="business-logo-preview" aria-hidden="true">
          {preview ? (
            <img
              src={preview}
              alt=""
              width={72}
              height={72}
              onError={() => {
                setError("이미지 파일 내용을 확인해 주세요.");
                if (input.current) input.current.value = "";
                onFile(null);
              }}
            />
          ) : (
            <span>로고</span>
          )}
        </div>
        <div className="business-logo-selection">
          <span className="business-logo-filename" role="status">
            {file ? file.name : "기업을 나타내는 로고를 선택해 주세요."}
          </span>
          <span className="field-hint" id={`${id}-hint`}>
            PNG, JPEG, WebP · 최대 2MB
          </span>
          <button
            ref={choose}
            type="button"
            className="button quiet"
            disabled={busy}
            aria-describedby={error ? `${id}-error` : `${id}-hint`}
            onClick={() => input.current?.click()}
          >
            {file ? "로고 변경" : "로고 선택"}
          </button>
        </div>
        <input
          ref={input}
          className="sr-only"
          tabIndex={-1}
          type="file"
          aria-label="기업 로고 파일"
          aria-invalid={Boolean(error)}
          aria-describedby={error ? `${id}-error` : `${id}-hint`}
          name="company_logo"
          required
          accept="image/png,image/jpeg,image/webp"
          disabled={busy}
          onInvalid={(event) => {
            event.preventDefault();
            setError("기업 로고를 선택해 주세요.");
            const first =
              event.currentTarget.form?.querySelector<HTMLInputElement>("input:invalid");
            if (first?.type === "file") choose.current?.focus();
            else first?.focus();
          }}
          onChange={(event) => {
            const selected = event.target.files?.[0] ?? null;
            if (
              selected &&
              (selected.size === 0 ||
                selected.size > 2 * 1024 * 1024 ||
                !["image/png", "image/jpeg", "image/webp"].includes(selected.type))
            ) {
              setError("2MB 이하의 PNG·JPEG·WebP 로고를 선택해 주세요.");
              event.target.value = "";
              onFile(null);
              return;
            }
            setError("");
            onFile(selected);
          }}
        />
      </div>
      {error ? (
        <p role="alert" className="field-error" id={`${id}-error`}>
          {error}
        </p>
      ) : null}
      <div className="legal-signup-field">
        <label className="consent">
          <input
            className="check"
            type="checkbox"
            required
            checked={authority}
            disabled={busy}
            aria-invalid={authorityError || undefined}
            aria-describedby={authorityError ? `${id}-authority-error` : undefined}
            onInvalid={(event) => {
              event.preventDefault();
              setAuthorityError(true);
              const first =
                event.currentTarget.form?.querySelector<HTMLInputElement>("input:invalid");
              if (first?.type !== "file") first?.focus();
            }}
            onChange={(event) => {
              setAuthorityError(false);
              onAuthority(event.target.checked);
            }}
          />
          <span>기업 로고를 표시할 권한이 있습니다.</span>
        </label>
        {authorityError ? (
          <p role="alert" className="field-error" id={`${id}-authority-error`}>
            기업 로고를 표시할 권한이 있는지 확인해 주세요.
          </p>
        ) : null}
      </div>
      <p className="field-hint">
        담당자 사진 대신 기업 로고를 올려 주세요. 등록한 로고와 기업 정보는 운영진이 검토합니다.
      </p>
    </fieldset>
  );
}
