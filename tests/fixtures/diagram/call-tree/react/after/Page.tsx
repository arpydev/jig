import { Card, type Tab } from "tiny-ui";
import { Closed, Details, Footer, Open, Row } from "./parts";

interface Props {
  items: string[];
  open: boolean;
  tab: Tab;
  Icon: () => unknown;
}

export function Page({ items, open, tab, Icon }: Props) {
  const Picked = open ? Open : Closed;
  return (
    <Card>
      <Card.Section>
        <Icon />
        <Picked />
        <tab.Panel />
      </Card.Section>
      {items.map((item) => (
        <Row name={item} />
      ))}
      {open && <Details />}
      <Footer />
    </Card>
  );
}
