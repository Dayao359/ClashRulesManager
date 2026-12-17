// Clash Rules Manager | Private device credential. Keep this file on this device.
function main(config, profileName) {
  var settings = __CRM_SETTINGS__;
  var rules = config.rules;
  if (!Array.isArray(rules)) return config;
  var providers = config["rule-providers"] || {};
  var groups = (config["proxy-groups"] || []).map(function (group) { return group.name; });
  // A partial mapping could change routing. Leave incompatible profiles intact.
  if (settings.groups.some(function (row) {
    var name = "crm-" + row[0], target = row[1];
    return (target !== "DIRECT" && target !== "REJECT" && groups.indexOf(target) < 0)
      || Object.prototype.hasOwnProperty.call(providers, name)
      || rules.some(function (rule) { return rule.indexOf("RULE-SET," + name + ",") === 0; });
  })) return config;

  // Remove only exact domain + action pairs from the original migration.
  var migrated = Object.create(null);
  settings.migrated.forEach(function (entry) { migrated[entry] = true; });
  var keep = rules.filter(function (rule) {
    var parts = rule.split(",");
    if (parts.length !== 3 || !/^DOMAIN(?:-SUFFIX|-KEYWORD)?$/.test(parts[0])) return true;
    return !migrated[parts[0] + "," + parts[1].toLowerCase() + "," + parts[2]];
  });
  var at = 0;
  var local = /^(?:(?:IP-CIDR6?|PROCESS-NAME),[^,]+|DOMAIN-SUFFIX,(?:localhost|local|lan|home\.arpa|localdomain|internal)),DIRECT(?:,no-resolve)?$/i;
  while (at < keep.length && local.test(keep[at])) at++;
  var merged = keep.slice(0, at);
  settings.groups.forEach(function (row) {
    var key = row[0], target = row[1], name = "crm-" + key;
    // Keep application exceptions just before their original domain block.
    while (at < keep.length && keep[at].indexOf("PROCESS-NAME,") === 0
           && keep[at].split(",")[2] === target) merged.push(keep[at++]);
    providers[name] = {
      type: "http", behavior: "classical", format: "yaml", proxy: "DIRECT",
      url: settings.base + "/rules/" + key + ".yaml",
      path: "./rules/" + name + ".yaml", interval: settings.interval,
      header: { Authorization: ["Bearer " + settings.token] }
    };
    merged.push("RULE-SET," + name + "," + target + ",no-resolve");
  });
  config["rule-providers"] = providers;
  config.rules = merged.concat(keep.slice(at));
  return config;
}
