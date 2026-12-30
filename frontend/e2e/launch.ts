import type { LaunchOptions } from '@playwright/test';

/*
 * How the suite's browser is started. On Windows, Chromium asks for a random local port for every
 * connection, and Windows refuses about one in 20,000 of those, however few ports are taken
 * (`net::ERR_NO_BUFFER_SPACE`): a page that loses one of its scripts so stays blank. A port picked
 * at random also blocks the next connection given the same one (`EADDRINUSE`). With the feature
 * asked for only on a Windows that does not exist, ports are taken in order and neither happens.
 *
 * The last switch of a name wins, so the feature Playwright turns on in its own is repeated first.
 */
export const PORTS_IN_ORDER: LaunchOptions = {
	args: [
		'--enable-features=CDPScreenshotNewSurface,' +
			'TcpPortRandomizationWin:TcpPortRandomizationWinVersionMinimum/1000'
	]
};
