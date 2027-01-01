import type { LaunchOptions } from '@playwright/test';

// quirk: Windows refuses about one in 20,000 of the random local ports Chromium asks for
export const PORTS_IN_ORDER: LaunchOptions = {
	args: [
		'--enable-features=CDPScreenshotNewSurface,' +
			'TcpPortRandomizationWin:TcpPortRandomizationWinVersionMinimum/1000'
	]
};
