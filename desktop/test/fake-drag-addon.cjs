const calls = [];

module.exports = {
	calls,
	startDrag(path) {
		calls.push({ verb: 'startDrag', path });
	},
	startStreamedDrag(partial, finished, name, total) {
		calls.push({ verb: 'startStreamedDrag', partial, finished, name, total });
	}
};
