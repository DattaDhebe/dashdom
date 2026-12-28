// Fictional intermediate stops, fetched only when the traveler requests them.
const stations = {
  G12: 'Willow Park',
  G18: 'West Market',
  G24: 'River Square',
  G30: 'South Quay'
};

export function stationList(id) {
  return ['North Station', stations[id], 'Harbor Pier'].join(' → ');
}
