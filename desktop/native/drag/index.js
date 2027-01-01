'use strict';

// quirk: Electron's startDrag always advertises copyLink, which some chat applications refuse as a drop

if (process.platform !== 'win32') {
	throw new Error('native drag: Windows only');
}

const addon = require('./build/Release/drag.node');

module.exports = {
	startDrag(filePath) {
		return addon.startDrag(filePath);
	},

	startStreamedDrag(partial, finished, name, total) {
		return addon.startStreamedDrag(partial, finished, name, total);
	}
};
