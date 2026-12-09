import { Buffer } from 'node:buffer';

// Vitest's JSDOM environment installs window constructors while keeping
// Node WebCrypto. Node 22.0 rejects ArrayBuffers from a different realm.
// Allocate test bytes in Node's realm so the real WebCrypto methods run.
globalThis.ArrayBuffer = Buffer.alloc(0).buffer.constructor as ArrayBufferConstructor;
globalThis.Uint8Array = Object.getPrototypeOf(Buffer) as Uint8ArrayConstructor;
