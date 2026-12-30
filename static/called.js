/** How a user is called on the page. The built-in account has the callsign of whoever is responsible for the station, on older installations "admin". */
export const called = (me, user) => (user === "admin" && me.owner ? me.owner : user);
