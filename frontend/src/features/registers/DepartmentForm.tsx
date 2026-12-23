import { useState, type SubmitEvent } from "react";
import { useTranslation } from "react-i18next";

import { api } from "../../api/client";
import { saveFailure, type ErrorKey } from "./editing";
import { EditPanel, FormFooter, TextField } from "./EditPanel";

/** Add (`departmentId` null) or rename a department (D148). The name is data, not a translated text. */
export function DepartmentForm({
  departmentId,
  currentName,
  onSaved,
  onClose,
}: {
  departmentId: string | null;
  currentName: string;
  onSaved: () => void;
  onClose: () => void;
}) {
  const { t } = useTranslation();
  const [name, setName] = useState(currentName);
  const [fieldError, setFieldError] = useState<ErrorKey | undefined>();
  const [formError, setFormError] = useState<ErrorKey | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (event: SubmitEvent) => {
    event.preventDefault();
    if (!name.trim()) {
      setFieldError("registers.errors.required");
      setFormError("registers.errors.checkFields");
      return;
    }
    setBusy(true);
    setFieldError(undefined);
    setFormError(null);
    try {
      const result = departmentId
        ? await api.PATCH("/departments/{department_id}", { params: { path: { department_id: departmentId } }, body: { name } })
        : await api.POST("/departments", { body: { name } });
      if (result.data) {
        onSaved();
        return;
      }
      const failure = saveFailure(result.response.status, result.error);
      setFieldError(failure.fields.name);
      setFormError(failure.message);
    } catch {
      setFormError("registers.errors.saveFailed");
    }
    setBusy(false);
  };

  return (
    <EditPanel title={t(departmentId ? "registers.form.editDepartment" : "registers.form.addDepartment")} onClose={onClose}>
      <form className="edit-form" noValidate onSubmit={(event) => void submit(event)}>
        <div className="edit-body">
          <TextField
            label={t("registers.columns.name")}
            required
            maxLength={100}
            value={name}
            error={fieldError}
            hint={t("registers.form.departmentHint")}
            onChange={setName}
          />
        </div>
        <FormFooter error={formError} busy={busy} onCancel={onClose} />
      </form>
    </EditPanel>
  );
}
