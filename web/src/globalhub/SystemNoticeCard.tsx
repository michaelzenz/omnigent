import { useEffect, useRef, useState } from "react";
import { XIcon } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Switch } from "@/components/ui/switch";
import { Textarea } from "@/components/ui/textarea";
import {
  BulkConversationMutationError,
  useBulkArchiveConversations,
  useBulkDeleteConversations,
} from "@/hooks/useConversations";
import {
  markSystemNoticeSeen,
  type SystemNotice,
  type SystemNoticeAction,
  type SystemNoticeChange,
  type SystemNoticeInput,
  type SystemNoticeValues,
  useClickSystemNoticeAction,
  useDismissSystemNotice,
  useSystemNotice,
} from "@/hooks/useGlobalHubNotice";
import { BoardMarkdown } from "./BoardMarkdown";
import { BOARD_COLUMN_CLASS } from "./boardLayout";
import { HtmlNoticeBody } from "./HtmlNoticeBody";
import { OpenSessionLink } from "./OpenSessionLink";

const APPLY_ARCHIVE_ACTION_ID = "apply_archive";
const SESSION_REMOVAL_ACTIONS = new Set(["apply_changes", APPLY_ARCHIVE_ACTION_ID]);

/** The notice pinned at the top of the board, e.g. the custodian's cleanup proposal. */
export function SystemNoticeCard() {
  const notice = useSystemNotice().data ?? null;
  const dismiss = useDismissSystemNotice();
  const noticeId = notice?.id ?? null;
  useEffect(() => {
    if (noticeId) markSystemNoticeSeen(noticeId);
  }, [noticeId]);

  if (!notice) return null;
  return (
    <div className={`${BOARD_COLUMN_CLASS} px-4 pt-4`}>
      <article
        className="rounded-xl border border-border bg-card shadow-sm"
        data-testid="system-notice-card"
      >
        <header className="flex items-start justify-between gap-3 border-b border-border px-4 py-3">
          <div className="min-w-0 border-l-2 border-primary/50 pl-2.5">
            <p className="text-[11px] font-semibold tracking-wide text-muted-foreground uppercase">
              System notice
            </p>
            <h2 className="text-base leading-snug font-semibold">{notice.title}</h2>
            {notice.publisher_label && (
              <div className="mt-0.5 flex items-center gap-2">
                <p className="min-w-0 truncate text-xs text-muted-foreground">
                  Published by {notice.publisher_label}
                </p>
                {notice.publisher_session_id && (
                  <OpenSessionLink
                    sessionId={notice.publisher_session_id}
                    label={`Open the ${notice.publisher_label} session`}
                  />
                )}
              </div>
            )}
          </div>
          <Button
            variant="ghost"
            size="icon-sm"
            aria-label="Dismiss system notice"
            title="Dismiss"
            disabled={dismiss.isPending}
            onClick={() => dismiss.mutate()}
          >
            <XIcon aria-hidden />
          </Button>
        </header>
        <div className="space-y-3 p-4">
          {dismiss.error && (
            <p role="alert" className="text-xs text-destructive">
              {dismiss.error.message}
            </p>
          )}
          {notice.body_kind === "html" && notice.body ? (
            // A new notice gets a fresh frame and forgets the clicks already sent.
            <HtmlNotice key={notice.id} notice={notice} html={notice.body} />
          ) : (
            <>
              {notice.body && (
                <div className="text-ui break-words">
                  <BoardMarkdown openSessionsInChat>{notice.body}</BoardMarkdown>
                </div>
              )}
              {actionForms(notice.actions).map((actions) => (
                // A new notice gets fresh forms, so its buttons start enabled.
                <ActionForm
                  key={`${notice.id}:${actions.map((action) => action.id).join("+")}`}
                  actions={actions}
                  noticeChanges={notice.changes ?? []}
                />
              ))}
            </>
          )}
        </div>
      </article>
    </div>
  );
}

/** An HTML notice: its buttons are in the frame, and each action is sent once. */
function HtmlNotice({ notice, html }: { notice: SystemNotice; html: string }) {
  const click = useClickSystemNoticeAction();
  const [sentIds, setSentIds] = useState<string[]>([]);
  // The actions sent or being sent; the frame can relay a click again before a render.
  const handled = useRef(new Set<string>());
  const labels = new Map(notice.actions.map((action) => [action.id, action.label ?? action.id]));
  const send = (actionId: string, inputs: SystemNoticeValues) => {
    if (handled.current.has(actionId)) return;
    handled.current.add(actionId);
    void click.mutateAsync({ actionId, inputs }).then(
      () => setSentIds((ids) => [...ids, actionId]),
      () => handled.current.delete(actionId),
    );
  };

  return (
    <div className="space-y-2">
      <HtmlNoticeBody html={html} actionIds={new Set(labels.keys())} onAction={send} />
      {labels.size > 0 && (
        <p className="text-xs text-muted-foreground">
          Buttons inside the notice send their action to the custodian.
        </p>
      )}
      {sentIds.map((actionId) => (
        <p key={actionId} role="status" className="text-xs text-muted-foreground">
          Sent to the custodian: {labels.get(actionId)}.
        </p>
      ))}
      {click.error && (
        <p role="alert" className="text-xs text-destructive">
          {click.error.message}
        </p>
      )}
    </div>
  );
}

/**
 * One form for the actions that share its inputs: the inputs, a switch per toggle group, and a
 * button per action. For the custodian's changes, the board itself deletes or archives the
 * sessions of the selected ``delete_session`` changes, and sends only the other selected
 * changes to the custodian.
 */
function ActionForm({
  actions,
  noticeChanges,
}: {
  actions: SystemNoticeAction[];
  noticeChanges: SystemNoticeChange[];
}) {
  const action = actions[0]!;
  const click = useClickSystemNoticeAction();
  const dismiss = useDismissSystemNotice();
  const bulkDelete = useBulkDeleteConversations();
  const bulkArchive = useBulkArchiveConversations();
  const [values, setValues] = useState(() => initialValues(action));
  const [pendingId, setPendingId] = useState<string | null>(null);
  const [removed, setRemoved] = useState<string | null>(null);
  const [failure, setFailure] = useState<string | null>(null);
  const change = (changes: SystemNoticeValues) =>
    setValues((current) => ({ ...current, ...changes }));
  const label = action.label ?? action.id;
  const done = click.isSuccess || dismiss.isSuccess;

  const submit = async (clicked: SystemNoticeAction) => {
    setFailure(null);
    setPendingId(clicked.id);
    try {
      const removals = SESSION_REMOVAL_ACTIONS.has(clicked.id)
        ? noticeChanges.filter(
            (proposed) =>
              proposed.kind === "delete_session" &&
              proposed.session &&
              values[proposed.id] === true,
          )
        : [];
      let rest = values;
      if (removals.length > 0) {
        const ids = removals.map((proposed) => proposed.session!);
        const archives = clicked.id === APPLY_ARCHIVE_ACTION_ID;
        if (archives) await bulkArchive.mutateAsync({ ids, archived: true });
        else await bulkDelete.mutateAsync({ ids });
        rest = {
          ...values,
          ...Object.fromEntries(removals.map((proposed) => [proposed.id, false])),
        };
        setValues(rest);
        setRemoved(
          `${archives ? "Archived" : "Deleted"} ${ids.length} session${ids.length === 1 ? "" : "s"}.`,
        );
      }
      const anyLeft = Object.values(rest).some((value) => value === true);
      if (!anyLeft && (removals.length > 0 || removed !== null)) {
        await dismiss.mutateAsync();
        return;
      }
      await click.mutateAsync({ actionId: clicked.id, inputs: rest });
    } catch (error) {
      if (error instanceof BulkConversationMutationError) {
        const failed = new Set(error.failed);
        setValues((current) => ({
          ...current,
          ...Object.fromEntries(
            noticeChanges
              .filter(
                (proposed) =>
                  proposed.kind === "delete_session" &&
                  proposed.session &&
                  current[proposed.id] === true &&
                  !failed.has(proposed.session),
              )
              .map((proposed) => [proposed.id, false]),
          ),
        }));
      }
      setFailure(error instanceof Error ? error.message : String(error));
    } finally {
      setPendingId(null);
    }
  };
  const sections = inputSections(action.inputs);
  const allToggles = toggleIds(action.inputs);
  // One group holding every toggle already has a switch for all of them.
  const oneGroupHoldsAll = sections.some(
    ({ group, inputs }) => group !== null && toggleIds(inputs).length === allToggles.length,
  );

  return (
    <section
      className="space-y-3 rounded-lg border border-border bg-muted/20 p-3"
      data-testid={`notice-action-${action.id}`}
    >
      {!oneGroupHoldsAll && (
        <SwitchAll name={`All of ${label}`} ids={allToggles} values={values} onChange={change} />
      )}
      {sections.map(({ group, inputs }) => (
        <div key={group ?? ""} className="space-y-2">
          {group !== null && (
            <div className="flex items-center justify-between gap-2">
              <span className="text-xs font-semibold tracking-wide text-muted-foreground uppercase">
                {group}
              </span>
              <SwitchAll
                name={`All in ${group}`}
                ids={toggleIds(inputs)}
                values={values}
                onChange={change}
              />
            </div>
          )}
          {inputs.map((input) => (
            <NoticeInputField
              key={input.id}
              input={input}
              value={values[input.id]}
              onChange={(value) => change({ [input.id]: value })}
            />
          ))}
        </div>
      ))}
      <div className="flex flex-wrap items-center gap-3">
        {actions.map((member) => (
          <Button
            key={member.id}
            size="sm"
            loading={pendingId === member.id}
            disabled={done || (pendingId !== null && pendingId !== member.id)}
            onClick={() => void submit(member)}
          >
            {member.label ?? member.id}
          </Button>
        ))}
        {(removed || click.isSuccess) && (
          <p role="status" className="text-xs text-muted-foreground">
            {[removed, click.isSuccess && "Sent to the custodian."].filter(Boolean).join(" ")}
          </p>
        )}
      </div>
      {failure && (
        <p role="alert" className="text-xs text-destructive">
          {failure}
        </p>
      )}
    </section>
  );
}

function actionForms(actions: SystemNoticeAction[]): SystemNoticeAction[][] {
  const forms: SystemNoticeAction[][] = [];
  for (const action of actions) {
    const form =
      action.inputs.length > 0
        ? forms.find(
            (members) => JSON.stringify(members[0]!.inputs) === JSON.stringify(action.inputs),
          )
        : undefined;
    if (form) form.push(action);
    else forms.push([action]);
  }
  return forms;
}

/** A switch for two or more toggles: on while all of them are on; flipping it sets them all. */
function SwitchAll({
  name,
  ids,
  values,
  onChange,
}: {
  name: string;
  ids: string[];
  values: SystemNoticeValues;
  onChange: (changes: SystemNoticeValues) => void;
}) {
  if (ids.length < 2) return null;
  return (
    <label className="flex items-center gap-2 text-xs text-muted-foreground">
      <Switch
        aria-label={name}
        checked={ids.every((id) => values[id] === true)}
        onCheckedChange={(checked) => onChange(Object.fromEntries(ids.map((id) => [id, checked])))}
      />
      All
    </label>
  );
}

function NoticeInputField({
  input,
  value,
  onChange,
}: {
  input: SystemNoticeInput;
  value: boolean | string | undefined;
  onChange: (value: boolean | string) => void;
}) {
  if (input.kind === "toggle") {
    return (
      <label className="flex items-center gap-2.5 text-sm">
        <Switch checked={value === true} onCheckedChange={onChange} />
        <span className="min-w-0 break-words">{input.label ?? input.id}</span>
      </label>
    );
  }
  const text = typeof value === "string" ? value : "";
  const placeholder = input.placeholder ?? undefined;
  return (
    <label className="flex flex-col gap-1.5">
      {input.label && (
        <span className="text-xs font-medium text-muted-foreground">
          {input.label}
          {input.required ? " *" : ""}
        </span>
      )}
      {input.kind === "textarea" ? (
        <Textarea
          value={text}
          placeholder={placeholder}
          onChange={(event) => onChange(event.target.value)}
        />
      ) : (
        <Input
          value={text}
          placeholder={placeholder}
          onChange={(event) => onChange(event.target.value)}
        />
      )}
    </label>
  );
}

function initialValues(action: SystemNoticeAction): SystemNoticeValues {
  return Object.fromEntries(
    action.inputs.map((input) => [
      input.id,
      input.kind === "toggle" ? (input.default ?? false) : "",
    ]),
  );
}

/** The inputs by group, each group where its first input is; ``null`` holds the ungrouped. */
function inputSections(
  inputs: SystemNoticeInput[],
): { group: string | null; inputs: SystemNoticeInput[] }[] {
  const sections = new Map<string | null, SystemNoticeInput[]>();
  for (const input of inputs) {
    const group = input.group ?? null;
    sections.set(group, [...(sections.get(group) ?? []), input]);
  }
  return [...sections].map(([group, members]) => ({ group, inputs: members }));
}

function toggleIds(inputs: SystemNoticeInput[]): string[] {
  return inputs.filter((input) => input.kind === "toggle").map((input) => input.id);
}
