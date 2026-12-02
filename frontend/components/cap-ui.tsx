import { useEffect, useRef, type ButtonHTMLAttributes, type InputHTMLAttributes, type ReactNode, type SelectHTMLAttributes } from "react";
import Link from "next/link";
import styles from "./cap-ui.module.css";

export function Button({ className = "", tone = "secondary", ...props }: ButtonHTMLAttributes<HTMLButtonElement> & {
  tone?: "primary" | "secondary" | "danger";
}) {
  return <button type="button" className={`${styles.button} ${styles[tone]} ${className}`} {...props}/>;
}

export function ActionLink({ href, children, tone = "secondary" }: { href: string; children: ReactNode; tone?: "secondary" | "primary" }) {
  return <Link href={href} className={`${styles.button} ${styles[tone]}`}>{children}</Link>;
}

export function Input(props: InputHTMLAttributes<HTMLInputElement>) {
  return <input {...props} className={`${styles.field} ${props.className ?? ""}`}/>;
}

export function Select(props: SelectHTMLAttributes<HTMLSelectElement>) {
  return <select {...props} className={`${styles.field} ${props.className ?? ""}`}/>;
}

export function Card({ title, action, children, id, icon }: { title: string; action?: ReactNode; children: ReactNode; id?: string; icon?: ReactNode }) {
  const heading = id && `${id}-title`;
  return <section className={styles.card} id={id} aria-labelledby={heading}>
    <header><div className={styles.cardTitle}>{icon && <span className={styles.cardIcon}>{icon}</span>}<h2 id={heading}>{title}</h2></div>{action}</header>{children}
  </section>;
}

export function Badge({ children, tone = "neutral" }: { children: ReactNode; tone?: "neutral" | "success" | "warning" }) {
  return <span className={`${styles.badge} ${styles[tone]}`}>{children}</span>;
}

export function DataTable({ caption, columns, children }: { caption: string; columns: string[]; children: ReactNode }) {
  return <div className={styles.tableFrame} role="region" aria-label={caption} tabIndex={0}>
    <table className={styles.table}>
      <thead><tr>{columns.map(column => <th key={column} scope="col">{column}</th>)}</tr></thead>
      <tbody>{children}</tbody>
    </table>
  </div>;
}

export function Menu({ label, children }: { label: ReactNode; children: ReactNode }) {
  return <details className={styles.menu}><summary>{label}</summary><div>{children}</div></details>;
}

export function Notice({ children, tone = "info" }: { children: ReactNode; tone?: "info" | "error" }) {
  return <p className={`${styles.notice} ${styles[tone]}`} role={tone === "error" ? "alert" : "status"}>{children}</p>;
}

export function StateMessage({ title, children, state = "empty" }: { title: string; children?: ReactNode; state?: "empty" | "loading" | "error" }) {
  return <div className={styles.state} data-state={state} role={state === "error" ? "alert" : state === "loading" ? "status" : undefined}>
    {state === "loading" && <span className={styles.loader} aria-hidden="true"/>}
    <strong>{title}</strong>{children && <div>{children}</div>}
  </div>;
}

export function PageHeader({ title, children, action, id, icon, embedded = false }: {
  title: ReactNode; children?: ReactNode; action?: ReactNode; id?: string; icon?: ReactNode; embedded?: boolean;
}) {
  return <header className={`${styles.pageHeader} ${embedded ? styles.embeddedHeader : ""}`} data-workspace-header={embedded ? undefined : true}>
    <div className={styles.headerIdentity}>
      {icon && <span className={styles.headerIcon}>{icon}</span>}
      <div><h1 id={id}>{title}</h1>{children}</div>
    </div>
    {action && <div className={styles.pageActions}>{action}</div>}
  </header>;
}

export function Breadcrumbs({ label, children }: { label: string; children: ReactNode }) {
  return <nav aria-label={label} className={styles.breadcrumbs}>{children}</nav>;
}

export function ConfirmDialog({ title, confirm, cancel, onConfirm, onClose }: {
  title: string; confirm: string; cancel: string; onConfirm: () => void; onClose: () => void;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => { ref.current?.showModal(); }, []);
  return <dialog className={styles.dialog} ref={ref} aria-label={title} onCancel={event => {
    event.preventDefault();
    onClose();
  }}>
    <h2>{title}</h2>
    <div><Button autoFocus onClick={onClose}>{cancel}</Button><Button tone="danger" onClick={onConfirm}>{confirm}</Button></div>
  </dialog>;
}
