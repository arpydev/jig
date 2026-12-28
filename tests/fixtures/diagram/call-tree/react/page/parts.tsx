import { Text as Words } from "tiny-ui";

export const Row = ({ name }: { name: string }) => <Words>{shorten(name)}</Words>;

export function Details() {
  return (
    <section>
      <Row name="details" />
    </section>
  );
}

export function Footer() {
  return <footer />;
}

export function Open() {
  return <p />;
}

export function Closed() {
  return <p />;
}

function shorten(name: string): string {
  return name.slice(0, 20);
}
