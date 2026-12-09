import React, { useEffect, useState } from 'react';
import { ShieldCheck, UserCheck, AlertCircle, X, History } from 'lucide-react';
import { eventsApi } from '../../api/events';
import { governanceApi } from '../../api/governance';
import { InstitutionMembership } from '../../types/auth';
import { EventResponse } from '../../types/events';

interface LegacyClaimReassignModalProps {
  isOpen: boolean;
  onClose: () => void;
  event: EventResponse;
  mode: 'CLAIM' | 'REASSIGN';
  adminInstitutionId?: number | null;
  onSuccess: (updatedEvent: EventResponse) => void;
}

export const LegacyClaimReassignModal: React.FC<LegacyClaimReassignModalProps> = ({
  isOpen,
  onClose,
  event,
  mode,
  adminInstitutionId,
  onSuccess,
}) => {
  const [members, setMembers] = useState<InstitutionMembership[]>([]);
  const [selectedOwnerId, setSelectedOwnerId] = useState<string>('');
  const [isLoadingMembers, setIsLoadingMembers] = useState<boolean>(false);
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!isOpen) return;
    let isCancelled = false;

    const loadEligibleOwners = async () => {
      setIsLoadingMembers(true);
      setError(null);
      try {
        const list = await governanceApi.listMembers({ status: 'ACTIVE' });
        if (isCancelled) return;
        const eligible = list.filter(
          (m) =>
            m.status === 'ACTIVE' &&
            (m.role === 'STUDENT_ORGANIZER' || m.role === 'COLLEGE_ADMIN')
        );
        setMembers(eligible);
        if (eligible.length > 0) {
          const defaultMember =
            eligible.find((m) => m.role === 'STUDENT_ORGANIZER' && m.user_id !== event.owner_user_id) ||
            eligible.find((m) => m.user_id !== event.owner_user_id) ||
            eligible[0];
          setSelectedOwnerId(String(defaultMember.user_id));
        } else {
          setSelectedOwnerId('');
        }
      } catch (err: any) {
        if (!isCancelled) {
          setError(err?.message || 'Failed to load eligible active institution members.');
        }
      } finally {
        if (!isCancelled) {
          setIsLoadingMembers(false);
        }
      }
    };

    loadEligibleOwners();
    return () => {
      isCancelled = true;
    };
  }, [isOpen, event.id, event.owner_user_id]);

  if (!isOpen) return null;

  const isClaim = mode === 'CLAIM';
  const isLegacyOrigin =
    Boolean(event.is_legacy) ||
    event.claimed_by_id != null ||
    (event.original_creator_id === null && event.institution_id != null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!selectedOwnerId) {
      setError('Please select an active institution member as event owner.');
      return;
    }

    setIsSubmitting(true);
    setError(null);
    try {
      const targetUserId = Number(selectedOwnerId);
      const updated = isClaim
        ? await eventsApi.claimLegacy(event.id, {
            new_owner_user_id: targetUserId,
            target_institution_id: adminInstitutionId ?? undefined,
          })
        : await eventsApi.reassignOwner(event.id, {
            new_owner_user_id: targetUserId,
          });
      onSuccess(updated);
      onClose();
    } catch (err: any) {
      setError(
        err?.message ||
          (isClaim
            ? 'Failed to claim legacy event.'
            : 'Failed to reassign event ownership.')
      );
    } finally {
      setIsSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 backdrop-blur-sm p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="legacy-claim-reassign-title"
    >
      <div className="bg-white rounded-2xl shadow-2xl border border-slate-200 max-w-lg w-full overflow-hidden">
        <div className="px-6 py-4 bg-slate-50 border-b border-slate-200 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="p-2 rounded-xl bg-amber-100 text-amber-800">
              {isClaim ? <ShieldCheck className="w-5 h-5" /> : <UserCheck className="w-5 h-5" />}
            </div>
            <div>
              <h2
                id="legacy-claim-reassign-title"
                className="text-base font-extrabold text-slate-900"
              >
                {isClaim ? 'Claim Legacy Event' : 'Reassign Event Ownership'}
              </h2>
              <p className="text-xs text-slate-500 line-clamp-1">
                #{event.id} · {event.name}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close ownership dialog"
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-200/70 transition-colors"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-6 space-y-4">
          <div className="rounded-xl border border-amber-200 bg-amber-50/70 p-3.5 text-xs text-amber-950 space-y-1">
            <div className="font-bold flex items-center gap-1.5">
              <History className="w-3.5 h-3.5 text-amber-700 shrink-0" />
              <span>Provenance Preservation Guarantee</span>
            </div>
            {isLegacyOrigin ? (
              <p>
                Original Creator: <span className="font-bold">Unknown</span>.{' '}
                {isClaim
                  ? 'Claiming binds this event to your institution with DRAFT status while keeping original creator permanently unattributed (NULL).'
                  : 'Reassigning operational ownership preserves unknown original creator provenance.'}
              </p>
            ) : (
              <p>
                Original Creator:{' '}
                <span className="font-bold">
                  {event.original_creator_name || `#${event.original_creator_id}`}
                </span>
                . Transferring operational ownership preserves original creator attribution.
              </p>
            )}
          </div>

          {!isClaim && event.owner_user_id != null && (
            <div className="text-xs text-slate-600 bg-slate-50 border border-slate-200 rounded-xl px-3.5 py-2.5">
              Current Operational Owner:{' '}
              <span className="font-bold text-slate-900">
                {event.owner_name || `User #${event.owner_user_id}`}
              </span>
            </div>
          )}

          {error && (
            <div
              role="alert"
              className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs flex items-start gap-2"
            >
              <AlertCircle className="w-4 h-4 shrink-0 text-rose-600 mt-0.5" />
              <span>{error}</span>
            </div>
          )}

          <div>
            <label
              htmlFor="new-event-owner-select"
              className="block text-xs font-bold text-slate-700 mb-1.5"
            >
              New Event Owner (Active Member)
            </label>
            {isLoadingMembers ? (
              <div className="text-xs text-slate-500 py-2">
                Loading active institution members...
              </div>
            ) : members.length === 0 ? (
              <div className="text-xs text-amber-700 bg-amber-50 border border-amber-200 rounded-xl p-3">
                No eligible active Student Organizers or College Admins found in this institution.
              </div>
            ) : (
              <select
                id="new-event-owner-select"
                aria-label="New Event Owner"
                value={selectedOwnerId}
                onChange={(e) => setSelectedOwnerId(e.target.value)}
                disabled={isSubmitting}
                className="w-full px-3.5 py-2.5 text-xs rounded-xl border border-slate-300 bg-white font-medium text-slate-900 focus:outline-none focus:ring-2 focus:ring-emerald-500"
              >
                {members.map((m) => (
                  <option key={m.user_id} value={String(m.user_id)}>
                    {m.user_full_name || m.user_email || `User #${m.user_id}`} ({m.role}
                    {m.user_email ? ` · ${m.user_email}` : ''})
                  </option>
                ))}
              </select>
            )}
          </div>

          <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100">
            <button
              type="button"
              onClick={onClose}
              disabled={isSubmitting}
              className="px-4 py-2 rounded-xl border border-slate-300 hover:bg-slate-50 text-slate-700 text-xs font-bold transition-colors disabled:opacity-50"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={isSubmitting || isLoadingMembers || !selectedOwnerId}
              className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold shadow-sm transition-colors disabled:opacity-50"
            >
              {isSubmitting
                ? isClaim
                  ? 'Claiming...'
                  : 'Reassigning...'
                : isClaim
                ? 'Confirm Claim & Assign Owner'
                : 'Confirm Ownership Reassignment'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
};
