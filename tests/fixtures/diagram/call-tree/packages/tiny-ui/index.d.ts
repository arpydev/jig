type Component<P> = (props: P) => unknown;
export declare const Card: Component<{ children?: unknown }> & { Section: Component<{ children?: unknown }> };
export declare const Text: Component<{ children?: unknown }>;
export declare function Menu(props: { children?: unknown }): unknown;
export declare namespace Menu {
  var Target: Component<object>;
}
export declare function Popover(props: { children?: unknown }): unknown;
export declare namespace Popover {
  var Target: Component<object>;
}
export interface Tab {
  Panel: Component<object>;
}
declare global {
  namespace JSX {
    interface IntrinsicElements {
      section: { children?: unknown };
    }
  }
}
