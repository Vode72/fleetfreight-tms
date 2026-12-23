import { useEffect, useId, useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { useAuth } from "../auth/useAuth";
import { InstallApp } from "../pwa/InstallApp";
import { OwnDepartment } from "./OwnDepartment";

/** Signed-in user (email and role), the user's own settings (D141) and the sign-out button. */
export function UserMenu() {
  const { t } = useTranslation();
  const { user, logout } = useAuth();
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  const [open, setOpen] = useState(false);
  const settingsId = useId();
  const settingsRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);

  // Escape and a press outside close the settings; Escape gives the focus back to the button.
  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key !== "Escape") return;
      event.stopPropagation(); // the phone's drawer around it stays open
      setOpen(false);
      buttonRef.current?.focus();
    };
    const onPress = (event: PointerEvent) => {
      if (event.target instanceof Node && !settingsRef.current?.contains(event.target)) setOpen(false);
    };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("pointerdown", onPress);
    return () => {
      document.removeEventListener("keydown", onKey, true);
      document.removeEventListener("pointerdown", onPress);
    };
  }, [open]);

  if (!user) return null;

  async function handleLogout() {
    setBusy(true);
    setFailed(false);
    const signedOut = await logout();
    if (!signedOut) {
      setBusy(false);
      setFailed(true);
    }
  }

  return (
    <div className="topbar-user" role="group" aria-label={t("auth.user.label")}>
      <span className="topbar-user-email">{user.email}</span>
      <span className="topbar-user-role">{t(`auth.roles.${user.role}`)}</span>
      {failed && (
        <span role="alert" className="topbar-user-error">
          {t("auth.logoutFailed")}
        </span>
      )}
      <InstallApp />
      <div className="user-settings" ref={settingsRef}>
        <button
          ref={buttonRef}
          type="button"
          aria-expanded={open}
          aria-controls={open ? settingsId : undefined}
          onClick={() => {
            setOpen((o) => !o);
          }}
        >
          {t("auth.user.settings")}
        </button>
        {open && (
          <div id={settingsId} className="user-settings-panel" role="group" aria-label={t("auth.user.settings")}>
            <OwnDepartment user={user} />
          </div>
        )}
      </div>
      <button
        type="button"
        disabled={busy}
        onClick={() => {
          void handleLogout();
        }}
      >
        {t("auth.logout")}
      </button>
    </div>
  );
}
