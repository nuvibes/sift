// SPDX-License-Identifier: AGPL-3.0-or-later

import { ipcMain } from 'electron';

import { screenOf, WINDOW_STAGE, type WindowStage } from './opening';
import { askingFrame, type ReachCheck } from './verbs';

export function registerWindowStage(
	reachOf: ReachCheck,
	drawn: (stage: WindowStage, look: unknown, screen: string) => void
): void {
	ipcMain.handle(WINDOW_STAGE, async (event, stage: unknown, look: unknown): Promise<boolean> => {
		const frame = askingFrame(event, reachOf, WINDOW_STAGE);
		if (frame === null) return false;
		if (stage !== 'painted' && stage !== 'usable') return false;
		drawn(stage, look, screenOf(frame.url));
		return true;
	});
}
