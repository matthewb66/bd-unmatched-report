from .ComponentListClass import ComponentList
from .ComponentClass import Component
from .ConfigClass import Config
import sys
# import asyncio
# import platform


class BOM:
    def __init__(self, conf: "Config"):
        try:
            self.complist = ComponentList()
            self.bdver_dict = self.get_project(conf)

            res = conf.bd.list_resources(self.bdver_dict)
            self.projver = res['href']
            thishref = f"{self.projver}/components"

            bom_arr = self.get_paginated_data(thishref, "application/vnd.blackducksoftware.bill-of-materials-6+json", conf)

            for comp in bom_arr:
                if 'componentVersion' not in comp:
                    continue

                compclass = Component(comp['componentName'], comp['componentVersionName'], comp)
                self.complist.add(compclass)

        except ValueError as v:
            conf.logger.error(v)
            sys.exit(-1)
        return

    @staticmethod
    def get_paginated_data(url, accept_hdr, conf):
        headers = {
            'accept': accept_hdr,
        }
        url = url + "?limit=1000"
        res = conf.bd.get_json(url, headers=headers)
        if 'totalCount' in res and 'items' in res:
            total_comps = res['totalCount']
        else:
            return []

        ret_arr = []
        downloaded_comps = 0
        while downloaded_comps < total_comps:
            downloaded_comps += len(res['items'])

            ret_arr += res['items']

            newurl = f"{url}&offset={downloaded_comps}"
            res = conf.bd.get_json(newurl, headers=headers)
            if 'totalCount' not in res or 'items' not in res:
                break

        return ret_arr

    @staticmethod
    def get_project(conf):
        params = {
            'q': "name:" + conf.bd_project,
            'sort': 'name',
        }

        ver_dict = None
        projects = conf.bd.get_resource('projects', params=params)
        for p in projects:
            if p['name'] == conf.bd_project:
                versions = conf.bd.get_resource('versions', parent=p, params=params)
                for v in versions:
                    if v['versionName'] == conf.bd_version:
                        ver_dict = v
                        break
                break
        else:
            conf.logger.error(f"Project '{conf.bd_project}' does not exist")
            sys.exit(2)

        if ver_dict is None:
            conf.logger.error(f"Version '{conf.bd_version}' does not exist in project '{conf.bd_project}'")
            sys.exit(2)

        return ver_dict
