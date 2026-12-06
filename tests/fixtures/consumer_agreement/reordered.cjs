module.exports = function build(inputs, getAccountMeta) {
  const accounts = { ledger: inputs.ledger, owner: inputs.owner };
  const instruction = {
    accounts: [getAccountMeta(accounts.owner), getAccountMeta(accounts.ledger)]
  };
  return instruction;
};
