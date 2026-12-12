import { Card, Empty, Typography } from "antd";

interface Props {
  title: string;
  note?: string;
}

/** Placeholder page for modules planned but not yet built. */
export function ComingSoonPage({ title, note }: Props) {
  return (
    <div>
      <Typography.Title level={3} style={{ marginBottom: 16 }}>
        {title}
      </Typography.Title>
      <Card>
        <Empty
          description={
            note ??
            `${title} will be built with the upcoming Product & Payment modules.`
          }
        />
      </Card>
    </div>
  );
}
