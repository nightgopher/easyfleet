// The same private endpoint used by fleet-magpie. Keep the original TLS host
// and certificate checks. Restrict the mapping to this dedicated Pi process.
const dns = require('node:dns')
const original = dns.lookup
dns.lookup = function (host, options, callback) {
  if (host !== 'magpie.hwj123hwj.asia') return original.apply(this, arguments)
  return original('100.64.0.1', options, callback)
}
require('node:module').syncBuiltinESMExports()
