import { useState } from "react";
import { Loader2, Trash2 } from "lucide-react";

interface DeleteInvestigationButtonProps {
  companyName: string;
  isDeleting: boolean;
  disabled?: boolean;
  onConfirmDelete: () => void;
}

export function DeleteInvestigationButton({
  companyName,
  isDeleting,
  disabled = false,
  onConfirmDelete,
}: DeleteInvestigationButtonProps) {
  const [confirming, setConfirming] = useState(false);

  if (isDeleting) {
    return (
      <span
        className="inline-flex items-center gap-1 rounded border border-rose-500/30 bg-rose-500/10 px-2 py-1 text-[11px] text-rose-300"
        onClick={(e) => e.stopPropagation()}
      >
        <Loader2 className="h-3 w-3 animate-spin" />
        Deleting
      </span>
    );
  }

  if (confirming) {
    return (
      <div
        className="inline-flex items-center gap-1.5"
        onClick={(e) => e.stopPropagation()}
      >
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            setConfirming(false);
            onConfirmDelete();
          }}
          aria-label={`Confirm delete ${companyName}`}
          className="rounded border border-rose-500/40 bg-rose-500/20 px-2 py-1 text-[11px] font-medium text-rose-200 transition-colors hover:bg-rose-500/30"
        >
          Confirm
        </button>
        <button
          type="button"
          onClick={(e) => {
            e.stopPropagation();
            setConfirming(false);
          }}
          aria-label={`Cancel delete ${companyName}`}
          className="rounded border border-slate-700 bg-obsidian-900 px-2 py-1 text-[11px] font-medium text-slate-300 transition-colors hover:bg-slate-800"
        >
          Cancel
        </button>
      </div>
    );
  }

  return (
    <button
      type="button"
      disabled={disabled}
      onClick={(e) => {
        e.stopPropagation();
        setConfirming(true);
      }}
      title={disabled ? "Cannot delete while running" : `Delete ${companyName}`}
      aria-label={`Delete ${companyName}`}
      className="rounded border border-transparent p-1.5 text-slate-500 transition-colors hover:border-rose-500/30 hover:bg-rose-500/10 hover:text-rose-300 disabled:cursor-not-allowed disabled:opacity-40"
    >
      <Trash2 className="h-3.5 w-3.5" />
    </button>
  );
}
