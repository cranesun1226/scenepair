"use client";

import { useEffect, useState } from "react";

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
      <label>
        기업 로고 파일
        <input
          type="file"
          name="company_logo"
          required
          accept="image/png,image/jpeg,image/webp"
          disabled={busy}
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
      </label>
      {preview ? (
        <img
          src={preview}
          alt="선택한 기업 로고 미리보기"
          width={160}
          height={80}
          style={{ objectFit: "contain" }}
          onError={() => {
            setError("이미지 파일 내용을 확인해 주세요.");
            onFile(null);
          }}
        />
      ) : null}
      <label className="consent">
        <input
          className="check"
          type="checkbox"
          required
          checked={authority}
          disabled={busy}
          onChange={(event) => onAuthority(event.target.checked)}
        />
        <span>기업 로고를 표시할 권한이 있습니다.</span>
      </label>
      <p className="field-hint">
        담당자 사진이 아닌 기업 로고를 올려 주세요. PNG, JPEG, WebP · 최대 2MB. 로고와 기업 정보는
        운영 검수를 거칩니다.
      </p>
      {error ? (
        <p role="alert" className="field-error">
          {error}
        </p>
      ) : null}
    </fieldset>
  );
}
