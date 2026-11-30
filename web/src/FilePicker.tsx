import { FileArrowUp, FileCsv, FileText, FileXls, Key, X } from "@phosphor-icons/react";
import { type DragEvent, useRef, useState } from "react";

function size(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(bytes < 10_240 ? 1 : 0)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1).replace(/\.0$/, "")} MB`;
}

/** "CSV", "XLSX", "JSON" from an accept list such as ".csv,text/csv". */
function kinds(accept: string): string[] {
  return [...new Set(accept.split(",").map((a) => a.trim()).filter((a) => a.startsWith("."))
    .map((a) => a.slice(1).toUpperCase()))];
}

function FileIcon({ name }: { name: string }) {
  const ext = name.split(".").pop()?.toLowerCase();
  const Icon = ext === "csv" ? FileCsv : ext === "xlsx" || ext === "xls" ? FileXls
    : ext === "json" ? Key : FileText;
  return <Icon size={22} aria-hidden />;
}

/** A drop zone with a real button instead of the browser's file input. The input stays
 * in the page (hidden) so keyboard and screen-reader users get the native dialog. */
export function FilePicker({ accept = "", maxBytes, file, onChange, savedName, hasSaved,
                             disabled, allowPaste }: {
  accept?: string; maxBytes?: number | null; file?: File; onChange: (file?: File) => void;
  savedName?: string | null; hasSaved?: boolean; disabled?: boolean; allowPaste?: boolean;
}) {
  const input = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [pasting, setPasting] = useState(false);
  const [text, setText] = useState("");
  const types = kinds(accept);
  const limits = [types.join(", "), maxBytes ? `up to ${size(maxBytes)}` : ""].filter(Boolean)
    .join(" · ");

  function pick(chosen?: File) {
    onChange(chosen);
    if (input.current) input.current.value = "";
  }

  function drop(event: DragEvent) {
    event.preventDefault();
    setOver(false);
    if (!disabled) pick(event.dataTransfer.files?.[0]);
  }

  const open = () => input.current?.click();
  if (pasting) {
    // Pasted text travels like a chosen file, so saving and encryption work the same way.
    return (
      <div className="file-paste">
        <textarea className="plain-textarea mono" rows={6} value={text} disabled={disabled}
                  spellCheck={false} aria-label="Paste the file's contents"
                  placeholder={'{ "type": "service_account", "client_email": "…", … }'}
                  onChange={(e) => {
                    setText(e.target.value);
                    onChange(e.target.value.trim()
                      ? new File([e.target.value], "pasted-key.json", { type: "application/json" })
                      : undefined);
                  }} />
        <button type="button" className="link" onClick={() => {
          setPasting(false); setText(""); onChange(undefined);
        }}>Choose a file instead</button>
      </div>
    );
  }
  const pasteLink = allowPaste && (
    <button type="button" className="link file-alt" disabled={disabled}
            onClick={() => { setPasting(true); onChange(undefined); }}>Paste the JSON instead</button>
  );
  return (
    <>
    <div className={`file-picker${over ? " over" : ""}${file ? " chosen" : ""}`}
         onDragOver={(e) => { e.preventDefault(); if (!disabled) setOver(true); }}
         onDragLeave={() => setOver(false)} onDrop={drop}>
      <input ref={input} type="file" accept={accept} hidden disabled={disabled}
             onChange={(e) => pick(e.target.files?.[0])} />
      {file ? (
        <>
          <span className="file-icon"><FileIcon name={file.name} /></span>
          <span className="file-text">
            <strong title={file.name}>{file.name}</strong>
            <span className="muted small">{size(file.size)}{hasSaved ? " · replaces the saved file" : ""}</span>
          </span>
          <button type="button" className="small-btn" disabled={disabled} onClick={open}>Change</button>
          <button type="button" className="icon-btn" disabled={disabled} aria-label="Remove file"
                  title="Remove file" onClick={() => pick(undefined)}><X size={15} aria-hidden /></button>
        </>
      ) : hasSaved ? (
        <>
          <span className="file-icon"><FileIcon name={savedName ?? "saved"} /></span>
          <span className="file-text">
            <strong>{savedName || "Saved file"}</strong>
            <span className="muted small">Saved and encrypted. Choose a file to replace it.</span>
          </span>
          <button type="button" className="small-btn" disabled={disabled} onClick={open}>Replace</button>
        </>
      ) : (
        <>
          <span className="file-icon"><FileArrowUp size={22} aria-hidden /></span>
          <span className="file-text">
            <span>Drop a file here, or</span>
            {limits && <span className="muted small">{limits}</span>}
          </span>
          <button type="button" className="small-btn" disabled={disabled} onClick={open}>Choose file</button>
        </>
      )}
    </div>
    {pasteLink}
    </>
  );
}
