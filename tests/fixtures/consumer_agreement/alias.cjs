module.exports = function build(inputs, getAccountMeta) {
  const accounts = { book: inputs.ledger, owner: inputs.owner };
  const instruction = {
    accounts: [getAccountMeta(accounts.book), getAccountMeta(accounts.owner)]
  };
  return instruction;
};
