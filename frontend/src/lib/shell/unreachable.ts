/**
 * The one sentence for "the server did not answer", wherever a screen has to say it. One wording,
 * so a word retired from it is retired everywhere at the same time.
 */
export const UNREACHABLE = "Sift couldn't be reached. Check that it's still running.";

/**
 * How long a page with nothing drawn waits for what it cannot draw without, before it says so: as
 * long as a playback plan or a Theater page is waited for. A slow server answers well inside it.
 */
export const DRAW_WAIT_MS = 15_000;
