declare module "ws" {
  import type { IncomingMessage } from "node:http";
  import type { EventEmitter } from "node:events";

  export class WebSocket extends EventEmitter {
    static readonly CONNECTING: number;
    static readonly OPEN: number;
    static readonly CLOSING: number;
    static readonly CLOSED: number;
    readonly readyState: number;
    send(data: string | Buffer, cb?: (err?: Error) => void): void;
    close(code?: number, data?: string | Buffer): void;
    terminate(): void;
    ping(): void;
  }

  export class WebSocketServer extends EventEmitter {
    constructor(options: {
      server?: unknown;
      noServer?: boolean;
      path?: string;
      port?: number;
      host?: string;
    });
    on(
      event: "connection",
      listener: (ws: WebSocket, request: IncomingMessage) => void
    ): this;
    on(event: string, listener: (...args: unknown[]) => void): this;
    close(cb?: (err?: Error) => void): void;
  }
}
