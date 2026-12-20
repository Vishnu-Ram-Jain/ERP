/**
 * An earlier print request whose answer never arrived (E2): after a reload, a crash or a lost connection. The server is
 * asked what became of it. If it was recorded, the list of open requests takes over; if not, sending it again uses the
 * same key, so it can never be recorded twice.
 */
import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Alert, Button, Space, Typography } from "antd";
import { fetchRequestStatus } from "./api";
import { previewUrl } from "./printFlow.ts";
import { canDrop, sameTags, type SentRequest } from "./sentRequest.ts";

export function EarlierRequest({ sent, ids, ready, busy, onSend, onRecorded, onDrop }: {
  sent: SentRequest;
  /** The tags selected on this page. */
  ids: number[];
  ready: boolean;
  busy: boolean;
  onSend: (sent: SentRequest) => void;
  /** The server has it: forget it here. */
  onRecorded: (sent: SentRequest) => void;
  onDrop: (sent: SentRequest) => void;
}) {
  const [early, setEarly] = useState(false);
  const status = useQuery({
    queryKey: ["tag-print-request-status", sent.key],
    queryFn: () => fetchRequestStatus(sent.key),
    staleTime: 0, gcTime: 0, retry: false, refetchOnWindowFocus: true,
  });
  const recorded = status.data?.recorded === true;
  useEffect(() => {
    if (recorded) onRecorded(sent);
    // Once per answer: the parent then drops this panel.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [recorded]);
  const when = new Date(sent.sent_at).toLocaleString();
  const many = sent.kind === "test" ? "a TEST ONLY label" : `${sent.ids.length} tag${sent.ids.length === 1 ? "" : "s"}`;
  const style = { marginBottom: 12 };

  if (recorded) return null;
  if (status.isPending) return <Alert type="info" showIcon style={style} message="Checking an earlier print request" description={`Sent ${when} for ${many}.`} />;
  if (!status.data) {
    return <Alert type="warning" showIcon style={style} message="An earlier print request could not be checked"
      description={`It was sent ${when} for ${many}, and the server's answer is not known. Printing waits until it has been checked, so that nothing is recorded twice.`}
      action={<Button size="small" loading={status.isFetching} onClick={() => status.refetch()}>Check again</Button>} />;
  }
  if (sent.kind === "labels" && !sameTags(sent, ids)) {
    return <Alert type="warning" showIcon style={style} message="Some of these tags are in an earlier request that is not finished"
      description={`It was sent ${when} for ${many}. Open it and finish it first.`}
      action={<Button size="small" href={previewUrl("labels", sent.ids)}>Open the earlier request</Button>} />;
  }
  const drop = async () => {
    const again = await status.refetch();
    if (again.data?.recorded !== false) return;
    if (canDrop(sent)) onDrop(sent);
    else setEarly(true);
  };
  return <Alert type="warning" showIcon style={style} message="An earlier print request did not get through"
    description={<>
      <div>It was sent {when} for {many}, with configuration version {sent.config_version}. The server has not recorded it and nothing was printed.</div>
      <Space style={{ marginTop: 8 }}>
        <Button size="small" type="primary" disabled={!ready} loading={busy} onClick={() => onSend(sent)}>Send it again</Button>
        <Button size="small" disabled={busy} onClick={drop}>Drop it</Button>
      </Space>
      {early && <div><Typography.Text type="secondary">It could still be on its way. It can be dropped two minutes after it was sent.</Typography.Text></div>}
    </>} />;
}
