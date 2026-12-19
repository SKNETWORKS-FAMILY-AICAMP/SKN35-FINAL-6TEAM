/**
 * 누르고 말하기: 브라우저 받아쓰기(Web Speech)가 없거나 막힐 때 쓰는 대체 경로입니다.
 * 마이크 소리를 메모리에만 모았다가 상담 세션의 받아쓰기 경로로 한 번 보내고 버립니다. 파일로 저장하지 않습니다.
 */

/** 한 번에 녹음하는 최대 길이. 넘으면 저절로 멈추고 보냅니다(서버 상한과 같게). */
export const MAX_RECORDING_MS = 30_000;
/** 받아쓰기 요청 한도. 서버는 공급자 호출에 20초까지 씁니다. */
export const TRANSCRIBE_TIMEOUT_MS = 25_000;

export interface Transcriber {
  readonly supported: boolean;
  /** 녹음을 시작합니다. 사용자 클릭 안에서 불러야 마이크 권한을 물을 수 있습니다. */
  start(onAutoStop: () => void): Promise<void>;
  /** 녹음을 멈추고 서버에서 받은 글을 돌려줍니다. 빈 글이면 "" 입니다. */
  stop(): Promise<string>;
  /** 보내지 않고 버립니다. */
  cancel(): void;
}

interface RecorderLike {
  readonly state: string;
  readonly mimeType: string;
  ondataavailable: ((event: { data: Blob }) => void) | null;
  onstop: (() => void) | null;
  start(timeslice?: number): void;
  stop(): void;
}

interface StreamLike {
  getTracks(): { stop(): void }[];
}

export interface TranscriberOptions {
  endpoint: string;
  fetch?: typeof fetch;
  getStream?: () => Promise<StreamLike>;
  createRecorder?: (stream: StreamLike) => RecorderLike;
  maxMs?: number;
  timeoutMs?: number;
}

const PREFERRED_TYPES = [
  "audio/webm;codecs=opus",
  "audio/webm",
  "audio/ogg;codecs=opus",
  "audio/mp4",
];

function defaultRecorder(stream: StreamLike): RecorderLike {
  const mimeType = PREFERRED_TYPES.find((type) => MediaRecorder.isTypeSupported?.(type));
  return new MediaRecorder(
    stream as MediaStream,
    mimeType ? { mimeType } : undefined,
  ) as unknown as RecorderLike;
}

function defaultStream(): Promise<StreamLike> {
  return navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true },
  });
}

export function transcriptionSupported(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof MediaRecorder !== "undefined" &&
    typeof navigator !== "undefined" &&
    typeof navigator.mediaDevices?.getUserMedia === "function"
  );
}

/** 화면에 그대로 보여 줄 한국어 안내를 담은 오류. */
export class TranscriptionError extends Error {
  /** 길이·사용량 한도에 걸린 실패. 화면에 '이용 제한'으로 보입니다. */
  readonly limit: boolean;
  constructor(message: string, limit = false) {
    super(message);
    this.limit = limit;
  }
}
/** 사용자가 끝내기를 눌러 그만둔 녹음·요청. 화면에 알리지 않습니다. */
export class TranscriptionCancelled extends Error {}

function failure(status: number, detail: string | undefined): Error {
  if (status === 413)
    return new TranscriptionError("말씀이 너무 깁니다. 30초 안으로 나누어 말씀해 주세요.", true);
  if (status === 429)
    return new TranscriptionError(
      "받아쓰기 사용량이 많아 잠시 쉬어야 합니다. 잠시 뒤 다시 말씀하거나 글로 입력해 주세요.",
      true,
    );
  // 503 은 꺼짐과 혼잡 둘 다라서, 서버가 준 안내가 있으면 그것을 씁니다.
  if (status === 503)
    return new TranscriptionError(detail || "서버 받아쓰기가 꺼져 있습니다. 글로 입력해 주세요.");
  return new TranscriptionError(
    detail || "말씀을 글로 바꾸지 못했습니다. 다시 말씀하거나 글로 입력해 주세요.",
  );
}

export function createServerTranscriber(options: TranscriberOptions): Transcriber {
  const request = options.fetch ?? ((...args: Parameters<typeof fetch>) => fetch(...args));
  const getStream = options.getStream ?? defaultStream;
  const createRecorder = options.createRecorder ?? defaultRecorder;
  const maxMs = options.maxMs ?? MAX_RECORDING_MS;
  const timeoutMs = options.timeoutMs ?? TRANSCRIBE_TIMEOUT_MS;
  const supported = options.createRecorder !== undefined || transcriptionSupported();
  let stream: StreamLike | null = null;
  let recorder: RecorderLike | null = null;
  let chunks: Blob[] = [];
  let limit: ReturnType<typeof setTimeout> | undefined;
  /** 시작·취소마다 올립니다. 마이크 권한을 기다리는 사이에 취소되면, 열린 마이크를 바로 닫습니다. */
  let generation = 0;
  /** 마이크를 여는 중인 시작. 그동안 다시 누르면 이것을 기다립니다. */
  let opening: Promise<void> | null = null;
  /** 올리는 중인 받아쓰기 요청. 취소하면 끊습니다. */
  let upload: AbortController | null = null;

  function releaseStream() {
    clearTimeout(limit);
    for (const track of stream?.getTracks() ?? []) track.stop();
    stream = null;
  }

  async function open(onAutoStop: () => void) {
    const mine = ++generation;
    chunks = [];
    let opened: StreamLike;
    try {
      opened = await getStream();
    } catch {
      throw new TranscriptionError(
        "마이크를 쓰지 못했습니다. 브라우저 사이트 설정에서 마이크를 허용하거나 글로 입력해 주세요.",
      );
    }
    if (mine !== generation) {
      // 기다리는 사이에 취소됐습니다. 녹음을 시작하지 않고 마이크를 놓습니다.
      for (const track of opened.getTracks()) track.stop();
      throw new TranscriptionCancelled();
    }
    stream = opened;
    const current = createRecorder(opened);
    current.ondataavailable = ({ data }) => {
      if (data.size) chunks.push(data);
    };
    recorder = current;
    current.start(1000);
    limit = setTimeout(onAutoStop, maxMs);
  }

  return {
    supported,
    async start(onAutoStop) {
      // 앞서 누른 시작이 마이크를 여는 중이면 그 결과를 기다립니다. 열렸으면 그대로 쓰고, 취소됐으면 새로 엽니다.
      while (opening) {
        await opening.catch(() => undefined);
        if (recorder) return;
      }
      if (recorder) return;
      const attempt = open(onAutoStop);
      opening = attempt;
      try {
        await attempt;
      } finally {
        if (opening === attempt) opening = null;
      }
    },
    async stop() {
      const current = recorder;
      recorder = null;
      if (!current) return "";
      const mine = generation;
      const type = current.mimeType || "audio/webm";
      await new Promise<void>((resolve) => {
        current.onstop = () => resolve();
        if (current.state === "inactive") resolve();
        else current.stop();
      });
      releaseStream();
      const audio = new Blob(chunks, { type });
      chunks = [];
      if (!audio.size || mine !== generation) return "";
      const controller = new AbortController();
      upload = controller;
      let timedOut = false;
      const timeout = setTimeout(() => {
        timedOut = true;
        controller.abort();
      }, timeoutMs);
      try {
        const response = await request(options.endpoint, {
          method: "POST",
          credentials: "same-origin",
          headers: { "Content-Type": type.split(";")[0], Accept: "application/json" },
          body: audio,
          signal: controller.signal,
        });
        const body = (await response.json().catch(() => ({}))) as {
          text?: unknown;
          detail?: unknown;
        };
        if (!response.ok)
          throw failure(response.status, typeof body.detail === "string" ? body.detail : undefined);
        return typeof body.text === "string" ? body.text.trim() : "";
      } catch (error) {
        if (error instanceof TranscriptionError) throw error;
        if (error instanceof Error && error.name === "AbortError") {
          if (!timedOut) throw new TranscriptionCancelled();
          throw new TranscriptionError(
            "받아쓰기 응답이 늦습니다. 다시 말씀하거나 글로 입력해 주세요.",
          );
        }
        throw new TranscriptionError(
          "받아쓰기 서버에 연결하지 못했습니다. 연결을 확인하거나 글로 입력해 주세요.",
        );
      } finally {
        clearTimeout(timeout);
        if (upload === controller) upload = null;
      }
    },
    cancel() {
      generation += 1;
      const current = recorder;
      recorder = null;
      chunks = [];
      if (current && current.state !== "inactive") {
        current.onstop = null;
        current.stop();
      }
      releaseStream();
      upload?.abort();
      upload = null;
    },
  };
}
