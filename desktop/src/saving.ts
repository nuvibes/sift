// SPDX-License-Identifier: AGPL-3.0-or-later

import { app, session } from 'electron';
import * as fs from 'node:fs';
import * as path from 'node:path';

import { ORIGIN as LOCAL_ORIGIN } from './backend';
import { markFromElsewhere, zoneFor } from './zone';

export function saveWithoutAsking(folder: () => string): void {
	session.defaultSession.on('will-download', (_event, item, contents) => {
		let directory = folder();
		if (!fs.existsSync(directory)) directory = app.getPath('downloads');
		const saved = path.join(directory, uniqueIn(directory, item.getFilename()));
		item.setSavePath(saved);
		const zone = zoneFor(
			item.getURL(),
			LOCAL_ORIGIN,
			contents.isDestroyed() ? null : contents.getURL()
		);
		item.once('done', (_done, state) => {
			if (state === 'completed') markFromElsewhere(saved, zone);
		});
	});
}

export function uniqueIn(directory: string, name: string): string {
	if (!fs.existsSync(path.join(directory, name))) return name;
	const extension = path.extname(name);
	const stem = name.slice(0, name.length - extension.length);
	for (let counter = 1; counter < 1000; counter += 1) {
		const tried = `${stem} (${counter})${extension}`;
		if (!fs.existsSync(path.join(directory, tried))) return tried;
	}
	return name;
}
