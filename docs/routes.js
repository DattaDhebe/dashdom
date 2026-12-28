// Fictional weekday services in departure order, shared by both languages.
const trains = [
  {id: 'G12', leaves: '07:55', arrives: '08:25', platform: 2, features: ['bike', 'quiet']},
  {id: 'G18', leaves: '08:10', arrives: '08:40', platform: 1, features: ['step-free', 'quiet']},
  {id: 'G24', leaves: '08:15', arrives: '08:45', platform: 3, features: ['bike', 'step-free']},
  {id: 'G30', leaves: '08:25', arrives: '08:55', platform: 2, features: ['bike', 'step-free', 'power']}
];

export function earliestTrain(features) {
  return trains.find(train => features.every(feature => train.features.includes(feature)));
}
