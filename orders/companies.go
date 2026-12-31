package main

// Company is a made-up company. Every visitor has their own market: Supply shares of each company.
type Company struct {
	ID     string `json:"id"`
	Name   string `json:"name"`
	Price  int    `json:"price"` // cents
	Supply int    `json:"supply"`
}

var companies = []Company{
	{ID: "saiga", Name: "Saiga Couriers", Price: 42_00, Supply: 500},
	{ID: "samal", Name: "Samal Turbines", Price: 118_50, Supply: 200},
	{ID: "ayran", Name: "Ayran & Sons", Price: 15_25, Supply: 1000},
	{ID: "tamga", Name: "Tamga Print", Price: 260_00, Supply: 5},
}

func findCompany(id string) (Company, bool) {
	for _, company := range companies {
		if company.ID == id {
			return company, true
		}
	}
	return Company{}, false
}
